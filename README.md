# Real-Time Urban Mobility Intelligence

Projet individuel du module Intégration continue et déploiement continu, EFREI Master 2 Data Engineering (DE2).

La plateforme collecte l'état des véhicules Dott à Paris (flux GBFS) et la météo (Open-Meteo), nettoie les données, les stocke dans PostgreSQL et Cassandra, les expose avec une API FastAPI et les affiche dans un tableau de bord Streamlit. Toute la livraison est automatisée avec Jenkins, SonarQube, Docker Hub, Kubernetes (K3s) et Docker Compose.

## Documentation

| Document | Contenu |
|---|---|
| [docs/DOCUMENTATION.md](docs/DOCUMENTATION.md) | Documentation technique complète du projet |
| [docs/GUIDE_TP.md](docs/GUIDE_TP.md) | Installation pas à pas de l'environnement de développement |
| [docs/PRODUCTION.md](docs/PRODUCTION.md) | Mise en production sur la VM dédiée avec Docker Compose |

## Architecture

Le projet tourne sur deux machines virtuelles Ubuntu 24.04 créées avec Multipass sur un Mac Apple Silicon.

| VM | Adresse | Contenu |
|---|---|---|
| tp-cicd (dev) | 192.168.252.2 | Code source, Jenkins, SonarQube, cluster K3s (application, Cassandra 3 nœuds, Prometheus, Grafana) |
| tp-cicd-prod (prod) | 192.168.252.3 | Docker, `docker-compose.yml` et `.env` uniquement |

Docker Hub fait le lien entre les deux : Jenkins publie les images depuis la VM de dev et la VM de prod les télécharge.

Fonctionnement de la chaîne :

1. Un `git push` sur `dev` déclenche le job Jenkins `urban-mobility` (vérification du dépôt toutes les 2 minutes).
2. Jenkins lance les tests et la couverture, l'analyse SonarQube et la Quality Gate.
3. Si tout est validé, Jenkins construit les images, les publie sur Docker Hub avec le tag `<build>-<commit>` et les déploie sur K3s.
4. Un `git push` sur `main` déclenche le job `urban-mobility-prod`, qui refait les mêmes contrôles puis met à jour la production avec `docker compose pull` et `docker compose up -d` sur la VM de prod.

## Résultats

| Élément | Résultat |
|---|---|
| Tests | 57 tests pytest réussis |
| Couverture | environ 96 % (seuil 80 %) |
| Quality Gate SonarQube | Passed |
| Images Docker Hub | `tito2025/urban-mobility-backend`, `-pipeline`, `-frontend` |
| Version en production | tag `8-2e46199` |
| Kubernetes | 8 pods Running dont 3 nœuds Cassandra, 4 volumes persistants Bound |

## Structure du dépôt

```text
common/          configuration et schéma PostgreSQL partagés
starter/api/     clients Dott GBFS et Open-Meteo
data_pipeline/   ETL : nettoyage, chargement PostgreSQL et Cassandra
backend/         API FastAPI
frontend/        tableau de bord Streamlit
tests/           tests pytest
jenkins/         image Jenkins et lancement de Jenkins et SonarQube
k8s/             manifests Kubernetes (application et Cassandra)
monitoring/      Prometheus et Grafana
scripts/         scénarios de test Cassandra
Jenkinsfile                 pipeline CI/CD
docker-compose.yml          production (images Docker Hub)
docker-compose.dev.yml      développement (construction locale)
sonar-project.properties    configuration SonarQube
```

## Lancement rapide

Tests en local :

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pytest --cov
```

Application en développement :

```bash
cp .env.example .env        # renseigner POSTGRES_PASSWORD
docker compose -f docker-compose.dev.yml up -d --build
```

Production (sur la VM de prod, dans `/home/deploy/prod`) :

```bash
docker compose pull
docker compose up -d
```

## Accès

| Service | Adresse |
|---|---|
| Tableau de bord (prod) | http://192.168.252.3:8501 |
| API (prod) | http://192.168.252.3:8000/docs |
| Tableau de bord (K3s) | http://192.168.252.2/ |
| Jenkins | http://192.168.252.2:8080 |
| SonarQube | http://192.168.252.2:9000 |
| Grafana | http://192.168.252.2:30300 |

Les interfaces web s'ouvrent avec Safari, car Chrome passe par un proxy qui bloque les adresses des VM sur ce poste.

## Sources de données

- Dott GBFS : https://gbfs.api.ridedott.com/public/v2/paris/gbfs.json
- Open-Meteo : https://api.open-meteo.com/v1/forecast

## Sécurité

Aucun mot de passe, token ou clé n'est présent dans le dépôt. Les fichiers `.env` sont ignorés par Git, les jetons sont stockés dans les credentials Jenkins et le Secret Kubernetes est créé directement sur le serveur.
