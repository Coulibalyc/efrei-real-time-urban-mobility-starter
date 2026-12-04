# Documentation — Real-Time Urban Mobility Intelligence

> Document de rendu. Les sections marquées **[À COMPLÉTER]** contiennent tes propres résultats.

## 1. Présentation et architecture

Plateforme qui collecte l'état des véhicules Dott à Paris (GBFS) et la météo (Open-Meteo), les nettoie, les stocke (PostgreSQL + Cassandra), les expose via une API FastAPI et les affiche dans un dashboard Streamlit. Le cycle de livraison est automatisé par Jenkins jusqu'à un cluster K3s.

Flux de données :
`Dott GBFS + Open-Meteo → pipeline ETL (Pandas) → PostgreSQL (état courant + KPI) / Cassandra (historique) → API FastAPI → Dashboard Streamlit`

Flux de livraison :
`git push (dev) → Jenkins (poll SCM) → pytest + couverture → SonarQube + Quality Gate → docker build → Docker Hub → SSH + kubectl apply (K3s) → rollout status + health check`

Infrastructure : VM Ubuntu 24.04 arm64 (Multipass, Mac Apple Silicon) jouant le rôle du serveur distant : Docker (Jenkins, SonarQube) + K3s (application, Cassandra, monitoring).

## 2. Choix technologiques et organisation du dépôt

| Choix | Raison |
|---|---|
| Streamlit (option A) | même langage que l'ETL et l'API, carte Folium + graphiques Plotly |
| SQLAlchemy Core | un seul schéma partagé pipeline/API, tests sur SQLite en mémoire |
| K3s | Kubernetes complet et léger, stockage `local-path` et Ingress Traefik intégrés |
| kube-prometheus-stack | Prometheus, Grafana, kube-state-metrics en une installation Helm |
| Tag d'image `BUILD-COMMIT` | chaque image est reliée à un build Jenkins et à un commit Git |

```
common/          config (variables d'environnement) + schéma PostgreSQL
starter/api/     clients Dott GBFS et Open-Meteo (fournis, gestion d'erreurs)
data_pipeline/   transform.py (règles ETL), load_postgres.py, load_cassandra.py, run.py
backend/app/     main.py (routes), queries.py (SQL), metrics.py (Prometheus)
frontend/        app.py (Streamlit), api_client.py (appels API, testé)
tests/           tests pytest
k8s/             manifests (app/, cassandra/), secret.example.yaml (modèle sans valeur)
monitoring/      valeurs Helm, ServiceMonitors, dashboard Grafana
jenkins/         image Jenkins + compose Jenkins/SonarQube
scripts/         scénarios Cassandra
```

## 3. Données et ETL

- Collecte toutes les `INGEST_INTERVAL_SECONDS` (300 s sur K3s) ; une erreur ponctuelle est loguée et la boucle continue.
- Panne Dott → la collecte échoue (pas de données partielles). Panne météo → snapshot enregistré sans météo.
- Nettoyage : id obligatoire, coordonnées numériques dans une zone autour de Paris (lat 48,6–49,1 ; lon 1,9–2,8), doublons supprimés (dernière remontée gardée), booléens normalisés, `last_reported` (POSIX) → date UTC.
- Unités : batterie `current_fuel_percent` 0–1 → 0–100 % (une valeur déjà entre 1 et 100 est gardée, sinon nulle) ; autonomie `current_range_meters` / 1000 → km.
- **Disponibilité (règle simplifiée)** : `disponible = non désactivé ET non réservé`. Ce n'est pas une garantie de disponibilité commerciale.
- Niveaux batterie : < 20 % critique (rouge), 20–40 % faible (orange), ≥ 40 % correct (vert).

### Stockage
| Base | Contenu | Alimentation |
|---|---|---|
| PostgreSQL `vehicles_current` | dernier état de chaque véhicule | remplacé à chaque collecte (transaction unique) |
| PostgreSQL `snapshot_kpis` | KPI agrégés par collecte | 1 ligne ajoutée par collecte → courbes d'évolution |
| PostgreSQL `weather_current` | dernière météo | remplacée à chaque collecte |
| Cassandra `vehicle_snapshots` | historique détaillé de chaque véhicule | 1 ligne par véhicule et par collecte |

Cassandra : `PRIMARY KEY ((bike_id, day), snapshot_ts)` + `CLUSTERING ORDER BY (snapshot_ts DESC)`. La clé de partition (véhicule, jour) borne la taille des partitions ; le clustering trie l'historique du plus récent au plus ancien. La synchronisation PostgreSQL/Cassandra est faite par le pipeline (pas de réplication native entre les deux).

## 4. API

Swagger : `http://IP_VM/docs`. Filtres communs : `min_battery`, `max_battery` (exclu), `min_range_km`, `max_range_km`, `available`, `vehicle_type`, `battery_level`.

| Endpoint | Rôle |
|---|---|
| `GET /api/health` | santé (200, ou 503 si PostgreSQL injoignable) |
| `GET /api/vehicles` | véhicules filtrés (`limit`) |
| `GET /api/kpis` | 7 KPI + date de dernière ingestion |
| `GET /api/stats/battery-distribution`, `/range-distribution`, `/status` | données des graphiques |
| `GET /api/history?hours=24` | évolution batterie moyenne / véhicules critiques |
| `GET /api/vehicle-types`, `GET /api/weather` | référentiel types, météo |
| `GET /metrics` | métriques Prometheus |

Exemple, cas d'usage du sujet : `GET /api/vehicles?max_battery=20`.

## 5. Tests, couverture et Quality Gate

- Commande : `pytest --cov --cov-report=xml:coverage.xml --junitxml=test-results.xml` (`.coveragerc` : `fail_under = 80`).
- Résultat : **[À COMPLÉTER : nombre de tests, % couverture SonarQube]**
- Périmètre exclu de la couverture : `frontend/app.py` (rendu de l'interface Streamlit, vérifié manuellement ; la logique est dans `frontend/api_client.py`, testée) et `starter/main.py` (script de démonstration du starter kit). `load_cassandra.connect()` et `run.main()` sont marqués `pragma: no cover` (connexion réelle à un cluster).
- Quality Gate `TP-CICD` (Overall Code) : Coverage < 80 → échec ; Duplicated Lines > 3 % → échec ; Reliability / Security rating pire que A → échec. Jenkins : `waitForQualityGate abortPipeline: true`.

## 6. Pipeline Jenkins et credentials

Étapes : Checkout → Préparation → Tests → Analyse SonarQube → Quality Gate → Build Docker → Publication Docker Hub → Déploiement Kubernetes → Vérification.

| ID credential Jenkins | Type | Usage |
|---|---|---|
| `sonar-token` | Secret text | jeton d'analyse SonarQube |
| `dockerhub-creds` | Username/password | identifiant + access token Docker Hub |
| `deploy-ssh` | SSH private key | utilisateur `deploy` sur la VM de dev (K3s) |
| `prod-ssh` | SSH private key | utilisateur `deploy` sur la VM de prod (Docker Compose) |

Aucune valeur secrète n'est dans le dépôt. Le Secret Kubernetes `mobility-secrets` est créé à la main (`k8s/secret.example.yaml` = modèle sans valeur).

## 7. Images Docker

| Image | Lien |
|---|---|
| backend | **[À COMPLÉTER : https://hub.docker.com/r/<user>/urban-mobility-backend]** |
| pipeline | **[À COMPLÉTER]** |
| frontend | **[À COMPLÉTER]** |

Images `python:3.12-slim`, dépendances installées avant la copie du code (cache), utilisateur non-root, `.dockerignore` (pas de tests, `.env`, `.git`). Tags : `<build>-<commit>` et `latest`. Vérifier une image sur un autre environnement : `docker run --rm -p 8000:8000 -e DATABASE_URL=... <user>/urban-mobility-backend:<tag>`.

## 8. Déploiement Kubernetes

- Namespace `mobility` ; Deployments `backend` (2 réplicas), `frontend`, `pipeline` ; StatefulSets `postgres` (1) et `cassandra` (3) avec volumes persistants ; Ingress Traefik.
- Accès : dashboard `http://IP_VM/`, API `http://IP_VM/api/...`, Grafana `http://IP_VM:30300`.
- Vérification : `kubectl -n mobility get pods,svc,pvc,endpoints,ingress`.
- Mise à jour : automatique par Jenkins (rolling update, `maxUnavailable: 0` sur l'API).
- Rollback : `kubectl -n mobility rollout history deployment/backend` puis `kubectl -n mobility rollout undo deployment/backend [--to-revision=N]`.

## 8 bis. Production (Docker Compose)

Deux VM Multipass : `tp-cicd` (dev : Jenkins, SonarQube, K3s) et `tp-cicd-prod` (prod : uniquement Docker, `docker-compose.yml` et `.env`). `docker-compose.yml` lance en production les images publiées sur Docker Hub (`tito2025/urban-mobility-*:<build>-<commit>`), sans build local : healthchecks, `restart: always`, réseaux séparés (bases non exposées), limites de ressources, rotation des logs, secrets dans `~/prod/.env` sur la VM de prod. Branche `dev` → K3s (recette) ; branche `main` → production : le job Jenkins `urban-mobility-prod` se connecte en SSH (credential `prod-ssh`) à la VM de prod et lance `docker compose pull && up -d`. Procédure, mise à jour et rollback : `docs/PRODUCTION.md`.

## 9. Cassandra : réplication et cohérence

- StatefulSet 3 réplicas, service headless `cassandra`, 1 PVC par pod, `GossipingPropertyFileSnitch`, DC `dc1`.
- Keyspace : `CREATE KEYSPACE mobility WITH replication = {'class': 'NetworkTopologyStrategy', 'dc1': 3};`
- **RF** = nombre de copies stockées (propriété du keyspace). **CL** = nombre de réplicas qui doivent répondre à une requête (choisi par requête). Avec RF=3 : ONE=1, QUORUM=2, ALL=3. Lecture forte si R + W > RF.
- Topologie : **[À COMPLÉTER : coller `nodetool status mobility`]**

| Scénario | Commande | CL | État des nœuds | Résultat | Interprétation |
|---|---|---|---|---|---|
| 1 sain | `cassandra_tests.sh s1` | ONE / QUORUM / ALL | 3 UN | | |
| 2 un nœud down | `s2` | ONE / QUORUM / ALL | 2 UN, 1 DN | | |
| 3 retour | `s3` | ALL | 3 UN | | |
| 4 deux nœuds down | `s4` | ONE / QUORUM / ALL | 1 UN, 2 DN | | |
| 5 cohérence | `s5` | écriture ONE, lectures ONE/QUORUM/ALL | 3 UN (hints désactivés) | | |

Le journal complet est dans `docs/cassandra-results.log`. Les niveaux de cohérence ne remplacent pas une stratégie applicative de gestion des conflits (Cassandra applique « la dernière écriture gagne » selon l'horodatage).

## 10. Monitoring

kube-prometheus-stack (Helm, `monitoring/values-kube-prometheus.yaml`). Prometheus collecte : métriques API (`http_requests_total`, `http_request_duration_seconds`, `mobility_last_ingestion_age_seconds`), pipeline (`pipeline_runs_total`, `pipeline_last_success_timestamp_seconds`, `pipeline_vehicles_collected`), Kubernetes (kube-state-metrics, cAdvisor). Dashboard Grafana « Urban Mobility — Supervision technique » : services up, nœuds Cassandra prêts, âge de l'ingestion, requêtes/s, latence p95, erreurs 5xx, pods non prêts, redémarrages, CPU/mémoire.

Dashboard métier (Streamlit) = flotte de véhicules pour l'exploitant ; supervision (Grafana) = santé technique de la plateforme.

## 11. Installation et variables d'environnement

Voir `docs/GUIDE_TP.md` pour toutes les étapes.

| Variable | Défaut | Rôle |
|---|---|---|
| `DATABASE_URL` | postgres local | connexion PostgreSQL (Secret sur K8s) |
| `CASSANDRA_HOSTS` | `localhost` | nœuds Cassandra (liste séparée par des virgules) |
| `CASSANDRA_RF` / `CASSANDRA_DC` | `1` / `dc1` | réplication du keyspace |
| `CASSANDRA_CONSISTENCY` | `LOCAL_QUORUM` | CL des écritures du pipeline |
| `CASSANDRA_ENABLED` | `true` | désactiver Cassandra |
| `INGEST_INTERVAL_SECONDS` | `300` | fréquence de collecte |
| `WEATHER_LATITUDE` / `WEATHER_LONGITUDE` | Paris | point météo |
| `API_URL` | `http://localhost:8000` | URL de l'API pour le dashboard |
