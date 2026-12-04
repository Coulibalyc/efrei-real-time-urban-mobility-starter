#!/usr/bin/env bash
# Tests de réplication / cohérence Cassandra (RF=3, 3 nœuds) sur K3s.
# Usage (dans la VM) :  ./scripts/cassandra_tests.sh <etape>
#   setup | topology | s1 | s2 | s3 | s4 | s5 | restore
# Chaque exécution est enregistrée dans docs/cassandra-results.log (preuve à rendre).
set -uo pipefail

NS=mobility
KS=mobility
LOG="$(dirname "$0")/../docs/cassandra-results.log"
mkdir -p "$(dirname "$LOG")"

log()  { echo -e "$*" | tee -a "$LOG"; }
title(){ log "\n==================== $* ($(date '+%F %T')) ===================="; }

# cql <pod> <consistency> "<requête>" : exécute une requête avec un niveau de cohérence
cql() {
  local pod=$1 cl=$2 q=$3
  log "\$ [$pod] CONSISTENCY $cl; $q"
  if kubectl -n $NS exec "$pod" -- cqlsh -e "CONSISTENCY $cl; $q" 2>&1 | tee -a "$LOG"; then
    log "→ RÉSULTAT : OK"
  else
    log "→ RÉSULTAT : ÉCHEC"
  fi
}

nodes() { log "\$ nodetool status $KS"; kubectl -n $NS exec cassandra-0 -- nodetool status $KS 2>&1 | tee -a "$LOG"; }

scale() {
  log "\$ kubectl scale statefulset cassandra --replicas=$1"
  kubectl -n $NS scale statefulset cassandra --replicas="$1"
  if [ "$1" -eq 3 ]; then
    kubectl -n $NS rollout status statefulset cassandra --timeout=900s
  else
    kubectl -n $NS wait --for=delete pod/cassandra-$1 --timeout=300s || true
    log "Attente de la détection de la panne par les autres nœuds (30 s)…"; sleep 30
  fi
  nodes
}

all_levels() {   # $1 = préfixe de clé ; écrit puis lit avec ONE, QUORUM, ALL
  for cl in ONE QUORUM ALL; do
    cql cassandra-0 $cl "INSERT INTO $KS.consistency_lab (id, valeur, ecrit_avec) VALUES ('$1-$cl', '$1', '$cl');"
    cql cassandra-0 $cl "SELECT * FROM $KS.consistency_lab WHERE id = '$1-$cl';"
  done
}

case "${1:-}" in
  setup)
    title "SETUP : keyspace RF=3 et table de test"
    cql cassandra-0 ONE "CREATE KEYSPACE IF NOT EXISTS $KS WITH replication = {'class': 'NetworkTopologyStrategy', 'dc1': 3};"
    cql cassandra-0 ONE "CREATE TABLE IF NOT EXISTS $KS.consistency_lab (id text PRIMARY KEY, valeur text, ecrit_avec text);"
    cql cassandra-0 ONE "DESCRIBE KEYSPACE $KS;" ;;
  topology)
    title "TOPOLOGIE : 3 nœuds UN, chaque nœud possède 100 % des données (RF=3)"
    nodes
    log "\$ nodetool getendpoints $KS consistency_lab s1-ONE   (les 3 réplicas d'une clé)"
    kubectl -n $NS exec cassandra-0 -- nodetool getendpoints $KS consistency_lab s1-ONE 2>&1 | tee -a "$LOG"
    kubectl -n $NS get pods -l app=cassandra -o wide | tee -a "$LOG" ;;
  s1)
    title "SCÉNARIO 1 : cluster sain (3/3)"; nodes; all_levels s1 ;;
  s2)
    title "SCÉNARIO 2 : un nœud indisponible (2/3)"; scale 2; all_levels s2
    log "Attendu : ONE OK, QUORUM OK (2 réponses possibles), ALL en échec." ;;
  s3)
    title "SCÉNARIO 3 : retour du nœud et convergence"; scale 3
    log "\$ nodetool repair $KS (sur cassandra-2)"
    kubectl -n $NS exec cassandra-2 -- nodetool repair $KS 2>&1 | tail -3 | tee -a "$LOG"
    cql cassandra-2 ALL "SELECT * FROM $KS.consistency_lab;"
    log "Attendu : les lignes s2-* écrites pendant la panne sont présentes sur cassandra-2." ;;
  s4)
    title "SCÉNARIO 4 : deux nœuds indisponibles (1/3)"; scale 1; all_levels s4
    log "Attendu : ONE OK, QUORUM et ALL en échec (une seule réponse possible)." ;;
  s5)
    title "SCÉNARIO 5 : cohérence (lectures après écritures)"
    scale 3
    log "Désactivation des hints pour rendre l'incohérence observable (test uniquement)"
    for p in 0 1 2; do kubectl -n $NS exec cassandra-$p -- nodetool disablehandoff; done
    cql cassandra-0 ALL "INSERT INTO $KS.consistency_lab (id, valeur, ecrit_avec) VALUES ('s5', 'v1', 'ALL');"
    scale 2   # cassandra-2 manque la prochaine écriture
    cql cassandra-0 ONE "INSERT INTO $KS.consistency_lab (id, valeur, ecrit_avec) VALUES ('s5', 'v2', 'ONE');"
    scale 3
    log "Lecture ONE coordonnée par cassandra-2 (peut renvoyer l'ancienne valeur v1) :"
    for i in 1 2 3; do cql cassandra-2 ONE "SELECT * FROM $KS.consistency_lab WHERE id='s5';"; done
    log "Lecture QUORUM (au moins un réplica à jour => v2, puis read repair) :"
    cql cassandra-2 QUORUM "SELECT * FROM $KS.consistency_lab WHERE id='s5';"
    log "Lecture ALL :"; cql cassandra-2 ALL "SELECT * FROM $KS.consistency_lab WHERE id='s5';"
    for p in 0 1 2; do kubectl -n $NS exec cassandra-$p -- nodetool enablehandoff; done
    log "Règle : lecture forte si R + W > RF (ex. QUORUM+QUORUM = 2+2 > 3)." ;;
  restore)
    title "RESTAURATION : retour à 3 nœuds"; scale 3 ;;
  *)
    echo "Usage : $0 setup|topology|s1|s2|s3|s4|s5|restore"; exit 1 ;;
esac
