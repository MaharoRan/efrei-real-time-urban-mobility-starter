# Real-Time Urban Mobility Intelligence

Supervision de la flotte de vélos Dott à Paris.

```text
API Dott + Open-Meteo -> pipeline (Pandas) -> PostgreSQL (état courant)
                                           -> Cassandra  (historique, 3 nœuds)
PostgreSQL + Cassandra -> API (FastAPI) -> dashboard (Streamlit)
```

Toutes les commandes se lancent dans **PowerShell**, à la racine du dépôt.

## 1. Prérequis

- Docker Desktop démarré, avec environ 9 Go de mémoire pour tout lancer à la fois
- Git
- Python 3.11 (uniquement pour lancer les tests sur la machine)

## 2. Configuration

```powershell
Copy-Item .env.example .env
```

Compléter `.env`. Ce fichier contient des secrets : ne jamais le committer.

| Variable | Valeur |
|---|---|
| `POSTGRES_PASSWORD` | mot de passe au choix |
| `SONARQUBE_DB_PASSWORD` | mot de passe au choix |
| `JENKINS_ADMIN_PASSWORD` | mot de passe au choix |
| `GRAFANA_ADMIN_PASSWORD` | mot de passe au choix |
| `SONAR_TOKEN` | créé à l'étape 5 |
| `DOCKERHUB_USER` | identifiant Docker Hub |
| `DOCKERHUB_TOKEN` | jeton d'accès Docker Hub (étape 6) |

## 3. Lancer l'application

PostgreSQL, Cassandra, pipeline, API et dashboard :

```powershell
$env:COMPOSE_BAKE="false"
docker compose up -d --build
```

Le premier démarrage prend plusieurs minutes : les nœuds Cassandra démarrent l'un après l'autre.

| Composant | Accès |
|---|---|
| Dashboard Streamlit | http://localhost:8501 |
| API (documentation) | http://localhost:8000/docs |
| PostgreSQL | `localhost:5433` |
| Cassandra | `localhost:9042` |

### Pipeline

Il collecte les données toutes les 5 minutes, sans action de votre part.

```powershell
docker compose logs -f pipeline                                  # suivre les collectes
docker compose exec pipeline python -m data_pipeline.run --once  # forcer une collecte
```

### PostgreSQL

```powershell
docker compose exec postgres psql -U mobility -d mobility -c "SELECT snapshot_at, vehicle_count, cassandra_status FROM ingestions ORDER BY snapshot_at DESC LIMIT 5;"
```

### Cassandra

```powershell
docker exec cass1 nodetool status mobility    # les 3 nœuds doivent être "UN"
docker exec cass1 cqlsh -e "CONSISTENCY QUORUM; SELECT snapshot_at, total_vehicles, available FROM mobility.snapshot_metrics WHERE day = toDate(now()) LIMIT 5;"
```

Le keyspace `mobility` a un facteur de réplication de 3. Tests de pannes avec les niveaux `ONE`, `QUORUM` et `ALL` (à lancer dans **Git Bash** ; le script arrête et redémarre des nœuds) :

```bash
bash database/cassandra/tests/consistency_tests.sh
```

## 4. Tests

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pytest --cov --cov-report=xml
```

## 5. SonarQube

```powershell
docker compose --profile ci up -d sonarqube
```

La première fois, sur http://localhost:9000 :

1. Se connecter avec `admin` / `admin`, puis changer le mot de passe.
2. Créer un jeton d'analyse (*My Account > Security*) et le copier dans `SONAR_TOKEN`.
3. Facultatif : dans *Quality Gates*, créer le Quality Gate `urban-mobility` (couverture d'au moins 80 %) et l'associer au projet après la première analyse.

Lancer une analyse, après les tests de l'étape 4 :

```powershell
docker compose run --rm sonar-scanner
```

## 6. Docker Hub

Créer un jeton d'accès avec les droits de lecture et d'écriture (*Account settings > Personal access tokens*), puis renseigner `DOCKERHUB_USER` et `DOCKERHUB_TOKEN`.

Jenkins publie les images automatiquement :

- `<utilisateur>/urban-mobility-api`
- `<utilisateur>/urban-mobility-dashboard`
- `<utilisateur>/urban-mobility-pipeline`

Chaque image porte deux tags : `latest` et l'identifiant court du commit.

Lancer l'application depuis les images publiées, sans les reconstruire :

```powershell
$env:DOCKERHUB_USER="maharoran"
$env:IMAGE_TAG="latest"        # ou un commit, pour revenir à une version précédente
$env:COMPOSE_BAKE="false"
docker compose build cass1     # l'image Cassandra est construite localement
docker compose pull api dashboard pipeline
docker compose up -d --no-build
```

## 7. Jenkins

L'application (étape 3), SonarQube (étape 5) et le jeton Docker Hub (étape 6) doivent être prêts.

```powershell
docker build -t local/urban-mobility-jenkins:dev jenkins
docker compose --profile ci up -d --no-build sonarqube-db sonarqube jenkins
```

Ouvrir http://localhost:8082 (utilisateur `admin`, mot de passe `JENKINS_ADMIN_PASSWORD`). Le job `urban-mobility` est déjà créé.

Chaque push sur la branche `dev` lance un build dans les 2 minutes environ, tant que Jenkins est démarré : tests, analyse SonarQube, construction des images, publication sur Docker Hub, déploiement et vérification. On peut aussi cliquer sur *Build Now*.

Pour un autre dépôt que celui par défaut, ajouter `GIT_REPOSITORY_URL=<url>` dans `.env`.

## 8. Supervision (Prometheus et Grafana)

```powershell
docker compose --profile monitoring up -d --no-build prometheus grafana cadvisor node-exporter blackbox
```

- Grafana : http://localhost:3000 (`admin` / `GRAFANA_ADMIN_PASSWORD`)
- Prometheus et ses alertes : http://localhost:9090/alerts

## 9. Arrêter et redémarrer

```powershell
docker compose --profile ci --profile monitoring stop    # tout arrêter, données conservées
docker compose --profile ci --profile monitoring start   # tout redémarrer
```

Ne pas utiliser `docker compose down -v` : l'option `-v` efface les données.

## Dépannage

| Problème | Solution |
|---|---|
| L'historique est vide ou `Connection refused` dans le pipeline | Vérifier que les nœuds Cassandra sont démarrés (`docker ps`) |
| Le build Jenkins échoue à l'analyse qualité | Attendre que SonarQube réponde, vérifier `SONAR_TOKEN` |
| Le build Jenkins échoue au déploiement | Démarrer l'application (étape 3) |
| Manque de mémoire | Arrêter la supervision, ou Jenkins et SonarQube |
| `.env` modifié sans effet | Relancer la commande `up -d` du service concerné |
