#!/usr/bin/env bash
# Tests de réplication et de cohérence (cahier des charges §5.8).
# Pré-requis : docker compose up -d --wait cass1 cass2 cass3
# Usage      : bash database/cassandra/tests/consistency_tests.sh 2>&1 | tee resultats.log
# Le script arrête et redémarre des nœuds. Il n'écrit que dans le keyspace mobility_test.

set -u
NODES="cass1 cass2 cass3"
T=mobility_test.kv

title() { printf '\n\n=== %s ===\n' "$*"; }
note()  { printf '\n--- %s\n' "$*"; }

run() { # nœud commande...
  local node=$1; shift
  printf '\n[%s]$ %s\n' "$node" "$*"
  docker exec "$node" "$@" 2>&1
  printf '(code retour : %s)\n' "$?"
}

cql() { # nœud niveau requête
  printf '\n[%s] CL=%s> %s\n' "$1" "$2" "$3"
  if docker exec "$1" cqlsh -e "CONSISTENCY $2; $3" 2>&1; then
    echo "=> SUCCES"
  else
    echo "=> ECHEC"
  fi
}

running() { [ "$(docker inspect -f '{{.State.Running}}' "$1")" = true ]; }

# Attend que chaque nœud démarré voie le bon nombre de nœuds UN et DN.
wait_cluster() {
  local up=0 n s ok i
  for n in $NODES; do running "$n" && up=$((up + 1)); done
  for i in $(seq 1 90); do
    ok=1
    for n in $NODES; do
      running "$n" || continue
      s=$(docker exec "$n" nodetool status 2>/dev/null)
      [ "$(grep -c '^UN' <<<"$s")" -eq "$up" ] &&
        [ "$(grep -c '^DN' <<<"$s")" -eq $((3 - up)) ] &&
        docker exec "$n" cqlsh -e 'SELECT key FROM system.local' >/dev/null 2>&1 || ok=0
    done
    [ "$ok" -eq 1 ] && return 0
    sleep 5
  done
  echo "ERREUR : le cluster n'a pas atteint l'état attendu" >&2
  exit 1
}

state() { # nœud observateur
  local n
  printf '\nConteneurs :'
  for n in $NODES; do running "$n" && printf ' %s=démarré' "$n" || printf ' %s=ARRETE' "$n"; done
  echo
  run "$1" nodetool status mobility_test
}

stop_nodes()  { note "docker stop $*";  docker stop "$@" >/dev/null;  wait_cluster; }
start_nodes() { note "docker start $*"; local n; for n in "$@"; do docker start "$n" >/dev/null; sleep 5; done; wait_cluster; }

wait_hints() { # nœuds qui détiennent des hints
  local n i
  for n in "$@"; do
    for i in $(seq 1 36); do
      docker exec "$n" nodetool listpendinghints 2>&1 | grep -q 'does not have any pending hints' && break
      sleep 5
    done
    run "$n" nodetool listpendinghints
  done
}

# Remet les trois nœuds en marche même si le script est interrompu.
trap 'docker start $NODES >/dev/null 2>&1' EXIT

wait_cluster
date

title "0. Topologie et réplication"
docker inspect -f '{{.Name}} {{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' $NODES
run cass1 cqlsh -e "DROP KEYSPACE IF EXISTS mobility_test;"
run cass1 cqlsh -e "CREATE KEYSPACE mobility_test WITH replication = {'class': 'NetworkTopologyStrategy', 'dc1': 3};
CREATE TABLE $T (grp text, id text, val text, PRIMARY KEY (grp, id));"
run cass1 cqlsh -e "DESCRIBE KEYSPACE mobility;" | grep -E 'cqlsh|CREATE KEYSPACE'
run cass1 cqlsh -e "DESCRIBE KEYSPACE mobility_test;" | grep -E 'CREATE KEYSPACE'
run cass1 nodetool status mobility
state cass1
run cass1 nodetool getendpoints mobility_test kv demo

title "1. Cluster sain"
state cass1
for cl in ONE QUORUM ALL; do
  cql cass1 $cl "INSERT INTO $T (grp, id, val) VALUES ('demo', 's1-$cl', 'sain');"
  cql cass1 $cl "SELECT id, val FROM $T WHERE grp = 'demo' AND id = 's1-$cl';"
done

title "2. Un noeud indisponible (cass3)"
stop_nodes cass3
state cass1
for cl in ONE QUORUM ALL; do
  cql cass1 $cl "INSERT INTO $T (grp, id, val) VALUES ('demo', 's2-$cl', 'cass3 arrete');"
  cql cass1 $cl "SELECT id, val FROM $T WHERE grp = 'demo' AND id = 's1-ONE';"
done
note "Contenu après les écritures (CL=QUORUM)"
cql cass1 QUORUM "SELECT id, val FROM $T WHERE grp = 'demo';"
note "Écritures gardées en attente pour cass3 (hinted handoff)"
sleep 12
run cass1 nodetool listpendinghints

title "3. Retour du noeud et convergence"
start_nodes cass3
state cass1
wait_hints cass1 cass2
note "On isole cass3 : sa réponse ne peut venir que de ses propres données"
stop_nodes cass1 cass2
state cass3
cql cass3 ONE "SELECT id, val FROM $T WHERE grp = 'demo';"
start_nodes cass1 cass2
cql cass1 ALL "SELECT id, val FROM $T WHERE grp = 'demo';"

title "4. Deux noeuds indisponibles (cass2 et cass3)"
stop_nodes cass2 cass3
state cass1
for cl in ONE QUORUM ALL; do
  cql cass1 $cl "INSERT INTO $T (grp, id, val) VALUES ('demo', 's4-$cl', 'un seul replica');"
  cql cass1 $cl "SELECT id, val FROM $T WHERE grp = 'demo' AND id = 's1-ONE';"
done
start_nodes cass2 cass3
wait_hints cass1
cql cass1 ALL "SELECT id, val FROM $T WHERE grp = 'demo';"

title "5. Cohérence selon les niveaux d'écriture et de lecture"
note "Le hinted handoff est désactivé sur le coordinateur pour qu'un réplica reste en retard."
read_key() { cql "$1" "$2" "SELECT id, val, WRITETIME(val) FROM $T WHERE grp = 'coh' AND id = '$3';"; }
write_key() { cql cass1 "$1" "INSERT INTO $T (grp, id, val) VALUES ('coh', '$2', '$3');"; }

title "5a. Ecriture QUORUM puis lecture ONE sur le réplica en retard (W+R = 3, pas > RF)"
write_key ALL a v1
run cass1 nodetool disablehandoff
stop_nodes cass3
write_key QUORUM a v2
start_nodes cass3
stop_nodes cass1 cass2
state cass3
read_key cass3 ONE a
start_nodes cass1 cass2
note "Même clé, tous les noeuds revenus"
read_key cass3 QUORUM a

title "5b. Ecriture QUORUM puis lecture QUORUM incluant le réplica en retard (W+R = 4 > RF)"
write_key ALL b v1
run cass1 nodetool disablehandoff
stop_nodes cass3
write_key QUORUM b v2
start_nodes cass3
stop_nodes cass1
state cass3
read_key cass3 QUORUM b
start_nodes cass1

title "5c. Ecriture ONE puis lecture QUORUM sur les deux autres réplicas (W+R = 3, pas > RF)"
write_key ALL c v1
run cass1 nodetool disablehandoff
stop_nodes cass2 cass3
write_key ONE c v2
start_nodes cass2 cass3
stop_nodes cass1
state cass2
read_key cass2 QUORUM c
start_nodes cass1
note "cass1 revenu : lecture ALL, la valeur la plus récente (timestamp) l'emporte"
read_key cass2 ALL c
note "La lecture précédente a réparé les réplicas en retard (read repair) : cass1 arrêté à nouveau"
stop_nodes cass1
read_key cass2 QUORUM c
start_nodes cass1

title "Etat final"
state cass1
date
