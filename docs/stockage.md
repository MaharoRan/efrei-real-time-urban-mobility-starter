# Stockage des données

## Rôle de chaque base

| Base | Contenu | Écriture |
|---|---|---|
| PostgreSQL | Dernier état des véhicules, météo, journal des ingestions | État courant remplacé à chaque collecte, dans une transaction |
| Cassandra | Historique des véhicules et indicateurs par snapshot | Ajout à chaque collecte |

## Alimentation

Il n'y a pas de réplication entre PostgreSQL et Cassandra. Le pipeline écrit
d'abord dans PostgreSQL, puis dans Cassandra, et consigne le résultat dans
`ingestions.cassandra_status` (`pending`, `success` ou `failed`).

Les deux écritures ne forment pas une transaction commune. Si Cassandra échoue,
l'état courant reste à jour, l'échec est enregistré et le snapshot n'est pas
rejoué : la collecte suivante reprend normalement. Les agrégats étant écrits en
dernier, un snapshot partiel n'apparaît pas dans les courbes d'évolution.

## Modèle Cassandra

| Table | Requête servie | Partition | Clustering | Rétention |
|---|---|---|---|---|
| `snapshot_metrics` | Évolution de la flotte sur une période | `day` | `snapshot_at` décroissant | 90 jours |
| `vehicle_history` | Historique d'un véhicule | `(bike_id, day)` | `snapshot_at` décroissant | 7 jours |

## Utilisation en local

```powershell
docker compose up -d
python -m data_pipeline.run --once
```

En local, Cassandra forme un cluster de trois nœuds (`cass1` à `cass3`,
datacenter `dc1`, un rack par nœud) sur le réseau `cass-net`. Le keyspace
(`keyspace.cql`) a un facteur de réplication de 3 et le pipeline écrit en `QUORUM`.
Le premier démarrage prend plusieurs minutes.

Le port 9042 de `cass1` est publié sur toutes les interfaces, sans
authentification : à n'utiliser que sur un réseau de confiance.

Lancé depuis Windows, le pipeline ne peut joindre que `cass1` :
`CASSANDRA_CONTACT_POINTS_ONLY=true` limite le pilote à ce nœud, qui coordonne la
réplication. Dans un conteneur du réseau `cass-net` ou sur Kubernetes, laisser
`false`. Conséquence : si `cass1` est arrêté, le pipeline lancé depuis Windows ne
peut plus écrire, même si le quorum est atteint.

Ce cluster local ne remplace pas le déploiement Kubernetes distant exigé.

PostgreSQL n'exécute `init.sql` qu'à la création de son volume : après une
modification du schéma, appliquer le changement à la main ou recréer le volume.
