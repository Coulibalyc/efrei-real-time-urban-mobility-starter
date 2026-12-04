# Documentation technique : Real-Time Urban Mobility Intelligence

## 1. Présentation et architecture

La plateforme collecte l'état des véhicules Dott à Paris (GBFS) et la météo (Open-Meteo), les nettoie, les stocke dans PostgreSQL et Cassandra, les expose avec une API FastAPI et les affiche dans un tableau de bord Streamlit. Le cycle de livraison est automatisé par Jenkins, du commit Git jusqu'au déploiement.

### Infrastructure

Deux machines virtuelles Ubuntu 24.04 arm64 sont créées avec Multipass sur un Mac Apple Silicon.

| VM | Adresse | Ressources | Contenu |
|---|---|---|---|
| tp-cicd (dev) | 192.168.252.2 | 4 CPU, 8 Go, 60 Go | Code source, Jenkins et SonarQube dans Docker, cluster K3s avec l'application, Cassandra 3 nœuds, Prometheus et Grafana |
| tp-cicd-prod (prod) | 192.168.252.3 | 2 CPU, 4 Go, 20 Go | Docker, `docker-compose.yml` et `.env` uniquement, sans code source |

Docker Hub relie les deux environnements : Jenkins publie les images depuis la VM de dev et la VM de prod les télécharge.

### Flux de données

Le pipeline ETL interroge Dott et Open-Meteo, nettoie les données avec Pandas, écrit l'état courant et les indicateurs dans PostgreSQL et l'historique détaillé dans Cassandra. L'API FastAPI lit PostgreSQL et le tableau de bord Streamlit n'utilise que l'API.

### Flux de livraison

| Branche | Job Jenkins | Contrôles | Déploiement |
|---|---|---|---|
| dev | urban-mobility | tests, couverture, SonarQube, Quality Gate | images publiées sur Docker Hub puis `kubectl apply` sur K3s via SSH |
| main | urban-mobility-prod | mêmes contrôles | images publiées sur Docker Hub puis `docker compose pull` et `up -d` sur la VM de prod via SSH |

Les deux jobs vérifient le dépôt toutes les 2 minutes (`pollSCM`). Un `git push` suffit à lancer toute la chaîne.

## 2. Choix technologiques et organisation du dépôt

| Choix | Raison |
|---|---|
| Streamlit (option A du sujet) | Même langage que l'ETL et l'API, carte Folium et graphiques Plotly |
| SQLAlchemy Core | Un seul schéma partagé entre le pipeline et l'API, tests possibles sur SQLite en mémoire |
| K3s | Kubernetes complet et léger, stockage `local-path` et Ingress Traefik intégrés |
| kube-prometheus-stack | Prometheus, Grafana et kube-state-metrics en une seule installation Helm |
| Docker Compose en production | Exigence du sujet : la VM de prod ne contient que le fichier compose |
| Tag d'image `<build>-<commit>` | Chaque image est reliée à un build Jenkins et à un commit Git |

| Dossier ou fichier | Contenu |
|---|---|
| `common/` | Configuration par variables d'environnement et schéma PostgreSQL |
| `starter/api/` | Clients Dott GBFS et Open-Meteo |
| `data_pipeline/` | `transform.py` (règles ETL), `load_postgres.py`, `load_cassandra.py`, `run.py` |
| `backend/app/` | `main.py` (routes), `queries.py` (SQL), `metrics.py` (Prometheus) |
| `frontend/` | `app.py` (Streamlit) et `api_client.py` (appels à l'API) |
| `tests/` | Tests pytest |
| `k8s/` | Manifests de l'application et de Cassandra, modèle de Secret sans valeur |
| `monitoring/` | Valeurs Helm, ServiceMonitors et tableau de bord Grafana |
| `jenkins/` | Image Jenkins et lancement de Jenkins et SonarQube |
| `scripts/` | Scénarios de test Cassandra |
| `docker-compose.yml` | Production à partir des images Docker Hub |
| `docker-compose.dev.yml` | Développement avec construction locale des images |

## 3. Données et ETL

La collecte a lieu toutes les 300 secondes. Si l'API Dott ne répond pas, la collecte est abandonnée pour ne pas enregistrer de données partielles. Si seule la météo est indisponible, le snapshot est enregistré sans météo. Dans les deux cas l'erreur est écrite dans les logs et la boucle continue.

Règles de nettoyage :

- identifiant obligatoire et coordonnées numériques dans une zone autour de Paris (latitude 48,6 à 49,1, longitude 1,9 à 2,8) ;
- doublons supprimés en gardant la remontée la plus récente de chaque véhicule ;
- batterie `current_fuel_percent` convertie de 0-1 en pourcentage, valeur incohérente remplacée par une valeur vide ;
- autonomie `current_range_meters` divisée par 1000 pour obtenir des kilomètres ;
- `last_reported` (timestamp POSIX) converti en date UTC.

Un véhicule est considéré disponible s'il n'est ni désactivé ni réservé. C'est une règle simplifiée et non une garantie de disponibilité commerciale. Les niveaux de batterie sont : critique sous 20 % (rouge), faible de 20 à 40 % (orange), correct à partir de 40 % (vert).

### Stockage

| Table | Contenu | Alimentation |
|---|---|---|
| PostgreSQL `vehicles_current` | Dernier état de chaque véhicule | Remplacée à chaque collecte dans une seule transaction |
| PostgreSQL `snapshot_kpis` | Indicateurs agrégés par collecte | Une ligne ajoutée par collecte, utilisée pour les courbes d'évolution |
| PostgreSQL `weather_current` | Dernière météo | Remplacée à chaque collecte |
| Cassandra `vehicle_snapshots` | Historique détaillé de chaque véhicule | Une ligne par véhicule et par collecte |

Dans Cassandra, la clé primaire est `((bike_id, day), snapshot_ts)` avec `CLUSTERING ORDER BY (snapshot_ts DESC)`. La partition (véhicule, jour) limite la taille des partitions et le clustering trie l'historique du plus récent au plus ancien. La synchronisation entre PostgreSQL et Cassandra est faite par le pipeline, il n'y a pas de réplication native entre les deux bases.

## 4. API

La documentation Swagger est disponible sur `/docs`. Les routes de données acceptent les filtres `min_battery`, `max_battery` (borne exclue), `min_range_km`, `max_range_km`, `available`, `vehicle_type` et `battery_level`.

| Endpoint | Rôle |
|---|---|
| `GET /api/health` | Santé de l'API : 200, ou 503 si PostgreSQL ne répond pas |
| `GET /api/vehicles` | Véhicules filtrés (`limit`) |
| `GET /api/kpis` | Indicateurs et date de dernière ingestion |
| `GET /api/stats/battery-distribution`, `/range-distribution`, `/status` | Données des graphiques |
| `GET /api/history?hours=24` | Évolution de la batterie moyenne et des véhicules critiques |
| `GET /api/vehicle-types`, `GET /api/weather` | Types de véhicules et météo |
| `GET /metrics` | Métriques Prometheus |

Le cas d'usage du sujet, afficher les véhicules dont la batterie est inférieure à 20 %, correspond à `GET /api/vehicles?max_battery=20`.

## 5. Tests, couverture et Quality Gate

- Commande : `pytest --cov --cov-report=xml:coverage.xml --junitxml=test-results.xml`.
- Résultat : 57 tests réussis, couverture d'environ 96 %. Le fichier `.coveragerc` fixe `fail_under = 80`, l'étape Tests de Jenkins échoue donc sous ce seuil.
- Périmètre exclu de la couverture : `frontend/app.py` (rendu de l'interface Streamlit vérifié manuellement, la logique testable est dans `frontend/api_client.py`), `starter/main.py` (script de démonstration du starter kit) et les fichiers `__init__.py` vides. `load_cassandra.connect()` et `run.main()` sont marqués `pragma: no cover` car ils demandent un vrai cluster.
- Quality Gate `TP-CICD`, définie par défaut dans SonarQube : échec si la couverture est inférieure à 80 %, si les lignes dupliquées dépassent 3 %, s'il y a de nouvelles issues ou si les security hotspots ne sont pas tous revus. Jenkins attend le verdict avec `waitForQualityGate abortPipeline: true`.
- Résultat : Quality Gate Passed.

## 6. Pipeline Jenkins et credentials

Étapes : Checkout, Préparation, Tests, Analyse SonarQube, Quality Gate, Build Docker, Publication Docker Hub, puis Déploiement Kubernetes et Vérification sur `dev`, ou Production (docker compose) sur `main`.

| Credential Jenkins | Type | Usage |
|---|---|---|
| `sonar-token` | Secret text | Jeton d'analyse SonarQube |
| `dockerhub-creds` | Username with password | Compte `tito2025` et access token Docker Hub |
| `deploy-ssh` | SSH private key | Utilisateur `deploy` de la VM de dev (K3s) |
| `prod-ssh` | SSH private key | Utilisateur `deploy` de la VM de prod (Docker Compose) |

Aucune valeur secrète n'est présente dans le dépôt. Le Secret Kubernetes `mobility-secrets` est créé à la main sur le serveur, `k8s/secret.example.yaml` n'est qu'un modèle sans valeur.

## 7. Images Docker

| Image | Lien |
|---|---|
| backend | https://hub.docker.com/r/tito2025/urban-mobility-backend |
| pipeline | https://hub.docker.com/r/tito2025/urban-mobility-pipeline |
| frontend | https://hub.docker.com/r/tito2025/urban-mobility-frontend |

Les images sont basées sur `python:3.12-slim`. Les dépendances sont installées avant la copie du code pour profiter du cache, le conteneur tourne avec un utilisateur non root et le `.dockerignore` exclut les tests, `.env` et `.git`. Chaque image a deux tags : `<build>-<commit>` et `latest`. La version en production est `8-2e46199`.

## 8. Déploiement Kubernetes (VM de dev)

- Namespace `mobility`.
- Deployments `backend` (2 réplicas), `frontend` et `pipeline`.
- StatefulSets `postgres` (1 réplica) et `cassandra` (3 réplicas), chacun avec un volume persistant `local-path`.
- Ingress Traefik : `/` vers le tableau de bord, `/api` et `/docs` vers l'API.
- Probes readiness et liveness, demandes et limites CPU et mémoire, `restartPolicy: Always`.

État vérifié avec `kubectl -n mobility get pods,svc,pvc` : 8 pods Running (2 backend, 3 Cassandra, frontend, pipeline, postgres), 5 services et 4 volumes persistants Bound (3 Cassandra de 3 Go et PostgreSQL de 2 Go).

Accès : tableau de bord `http://192.168.252.2/`, API `http://192.168.252.2/api/...`, Grafana `http://192.168.252.2:30300`.

Mise à jour : automatique par Jenkins, avec un rolling update (`maxUnavailable: 0` sur l'API). Chaque déploiement est annoté avec le numéro du build.

Retour arrière : `kubectl -n mobility rollout history deployment/backend` puis `kubectl -n mobility rollout undo deployment/backend`, ou `--to-revision=N`. Le retour arrière nécessite au moins deux révisions : avec un seul déploiement, Kubernetes répond qu'il n'existe pas d'historique.

## 9. Production avec Docker Compose (VM de prod)

La VM `tp-cicd-prod` contient uniquement `/home/deploy/prod/docker-compose.yml` et `/home/deploy/prod/.env`. Aucune image n'y est construite : le fichier compose lance les images validées par Jenkins et publiées sur Docker Hub, avec le tag écrit dans `.env`.

Caractéristiques du fichier `docker-compose.yml` :

- images `tito2025/urban-mobility-*:${IMAGE_TAG}` sans section `build` ;
- `restart: always` sur tous les services ;
- healthchecks sur PostgreSQL, Cassandra et l'API, et `depends_on` avec `condition: service_healthy` ;
- deux réseaux : `backend` (bases, pipeline, API) et `frontend` (API, tableau de bord), sans port publié pour les bases ;
- limites de mémoire et de CPU par service, rotation des logs ;
- volumes nommés pour les données ;
- mot de passe uniquement dans `.env` (droits 600, propriétaire `deploy`).

Accès : tableau de bord `http://192.168.252.3:8501`, API `http://192.168.252.3:8000/docs`.

Déploiement automatique : le job `urban-mobility-prod` copie `docker-compose.yml` sur la VM de prod, écrit le nouveau tag dans `.env`, lance `docker compose pull` puis `docker compose up -d` et vérifie `/api/health`.

Retour arrière : remettre l'ancien `IMAGE_TAG` dans `.env` puis lancer `docker compose up -d`.

En production, Cassandra n'a qu'un nœud (RF = 1) pour tenir dans 4 Go. La réplication sur trois nœuds est réalisée sur le cluster K3s de la VM de dev.

## 10. Cassandra : réplication et cohérence

- StatefulSet de 3 réplicas, service headless `cassandra`, un volume persistant par pod, snitch `GossipingPropertyFileSnitch`, datacenter `dc1`, démarrage ordonné (`OrderedReady`).
- Keyspace : `CREATE KEYSPACE mobility WITH replication = {'class': 'NetworkTopologyStrategy', 'dc1': 3};`

Le facteur de réplication (RF) est le nombre de copies stockées de chaque donnée, c'est une propriété du keyspace. Le niveau de cohérence (CL) est le nombre de réplicas qui doivent répondre pour qu'une requête réussisse, il se choisit pour chaque requête. Avec RF = 3 : ONE demande 1 réponse, QUORUM 2 et ALL 3. Une lecture voit forcément la dernière écriture si R + W > RF, par exemple QUORUM en écriture et en lecture.

Les scénarios sont lancés avec `scripts/cassandra_tests.sh` (`setup`, `topology`, `s1` à `s5`, `restore`). Un nœud est rendu indisponible avec `kubectl scale statefulset cassandra --replicas=2` : le pod disparaît mais son volume est conservé.

| Scénario | État des nœuds | Comportement attendu | Explication |
|---|---|---|---|
| 1. Cluster sain | 3 UN | ONE, QUORUM et ALL réussissent | Les trois réplicas répondent |
| 2. Un nœud arrêté | 2 UN, 1 DN | ONE et QUORUM réussissent, ALL échoue | Il reste deux réponses possibles |
| 3. Retour du nœud | 3 UN | Le nœud rejoint l'anneau et récupère les écritures faites pendant la panne | Hinted handoff et `nodetool repair` |
| 4. Deux nœuds arrêtés | 1 UN, 2 DN | ONE réussit, QUORUM et ALL échouent | Une seule réponse possible |
| 5. Cohérence | 3 UN, hints désactivés | Une lecture ONE peut renvoyer l'ancienne valeur, QUORUM et ALL renvoient la nouvelle | R + W > RF garantit la dernière valeur |

Pour chaque scénario, le script affiche la commande, le niveau de cohérence, l'état des nœuds (`nodetool status`) et le résultat (OK ou ÉCHEC). Les sorties sont conservées dans `docs/cassandra-results.log`. Les niveaux de cohérence ne remplacent pas une gestion des conflits côté application : Cassandra applique la règle de la dernière écriture gagnante selon l'horodatage.

## 11. Monitoring

La supervision est installée avec kube-prometheus-stack (Helm, `monitoring/values-kube-prometheus.yaml`). Prometheus collecte les métriques de l'API (`http_requests_total`, `http_request_duration_seconds`, `mobility_last_ingestion_age_seconds`), du pipeline (`pipeline_runs_total`, `pipeline_last_success_timestamp_seconds`, `pipeline_vehicles_collected`) et de Kubernetes (kube-state-metrics, cAdvisor).

Le tableau de bord Grafana « Urban Mobility, supervision technique » affiche l'état de l'API et du pipeline, le nombre de nœuds Cassandra prêts sur 3, l'âge de la dernière ingestion, les requêtes par seconde, la latence p95, le taux d'erreurs 5xx, les pods non prêts, les redémarrages et la consommation CPU et mémoire par pod.

Le tableau de bord métier Streamlit sert à l'exploitant de la flotte. Grafana sert à l'équipe technique pour surveiller la plateforme.

## 12. Installation et variables d'environnement

L'installation complète est décrite dans `docs/GUIDE_TP.md` (VM de dev) et `docs/PRODUCTION.md` (VM de prod).

| Variable | Valeur par défaut | Rôle |
|---|---|---|
| `DATABASE_URL` | PostgreSQL local | Connexion PostgreSQL (Secret sur Kubernetes) |
| `CASSANDRA_HOSTS` | `localhost` | Nœuds Cassandra, séparés par des virgules |
| `CASSANDRA_RF` / `CASSANDRA_DC` | `1` / `dc1` | Réplication du keyspace |
| `CASSANDRA_CONSISTENCY` | `LOCAL_QUORUM` | Niveau de cohérence des écritures du pipeline |
| `CASSANDRA_ENABLED` | `true` | Active ou non l'écriture dans Cassandra |
| `INGEST_INTERVAL_SECONDS` | `300` | Fréquence de collecte |
| `WEATHER_LATITUDE` / `WEATHER_LONGITUDE` | Paris | Point météo |
| `API_URL` | `http://localhost:8000` | Adresse de l'API pour le tableau de bord |
| `DOCKERHUB_USER` / `IMAGE_TAG` | aucune | Images utilisées par `docker-compose.yml` en production |
| `POSTGRES_PASSWORD` | aucune | Mot de passe PostgreSQL, uniquement dans `.env` |

## 13. Difficultés rencontrées

| Problème | Solution |
|---|---|
| Chrome passe par un proxy qui bloque les adresses des VM | Utilisation de Safari pour les interfaces web |
| Le fond de carte CARTO demande une clé API | Remplacement par les tuiles OpenStreetMap |
| SonarQube refuse les webhooks vers une adresse locale | Désactivation de la validation des webhooks locaux dans les paramètres de sécurité |
| Le plugin Coverage de Jenkins refuse `coverage.xml` (doublons `__init__.py`) | Exclusion des `__init__.py` dans `.coveragerc` et `ignoreParsingErrors: true` |
| Délai dépassé pendant le push vers Docker Hub | `"max-concurrent-uploads": 1` dans `/etc/docker/daemon.json` |
| Erreur `libcrypto` au chargement de la clé SSH dans Jenkins | Clé privée recopiée en entier avec une ligne vide à la fin |
| `rollout undo` impossible avec une seule révision | Le retour arrière demande au moins deux déploiements |
| Mémoire limitée (16 Go pour les deux VM) | Heap Cassandra réduit, limites sur les pods, SonarQube arrêté si nécessaire |
