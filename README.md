# EFREI – Real-Time Urban Mobility Intelligence

> 📘 **Guide pas à pas du TP : [docs/GUIDE_TP.md](docs/GUIDE_TP.md)** — Documentation du projet : [docs/DOCUMENTATION.md](docs/DOCUMENTATION.md)

**Classe : DE2 | Matière : Intégration et déploiement continu | Projet individuel**

Ce dépôt fournit un point de départ commun pour le projet *Real-Time Urban Mobility Intelligence*. Il contient deux clients Python permettant de vérifier l'accès aux sources de données publiques Dott GBFS et Open-Meteo, ainsi qu'un programme de démonstration.

> Le Starter Kit n'est pas la solution du projet. Vous devez concevoir et développer le pipeline Data, les stockages, le backend, le frontend, les tests, la chaîne CI/CD, les images Docker, le déploiement Kubernetes et le monitoring. Le cahier des charges détaillé sera fourni séparément.

## 1. Contexte

Une entreprise de mobilité souhaite superviser une flotte de vélos électriques à Paris. Les données doivent être collectées, contrôlées, historisées et exposées dans une application Web de supervision.

Vous devez transformer ce socle en une plateforme Full-Stack Data & DevOps :
- ingestion et transformation des données ;
- stockage PostgreSQL et Cassandra ;
- API backend avec FastAPI ;
- application de supervision interactive : Python (Streamlit) ou JavaScript (React) au choix ;

- tests et qualité logicielle avec SonarQube ;
- CI/CD avec Jenkins et GitHub ;
- images Docker publiées sur Docker Hub ;
- déploiement Kubernetes sur Minikube ;
- monitoring Prometheus et Grafana.

## 2. Sources de données

### Dott – GBFS
- Flux de découverte : https://gbfs.api.ridedott.com/public/v2/paris/gbfs.json
- Flux véhicules : `free_bike_status`
- Flux stations/points virtuels : `station_information` et `station_status`
- Documentation du standard : https://gbfs.org/

Le flux est public et ne nécessite pas de clé API au moment de la préparation du Starter Kit. Sa disponibilité, ses champs et ses conditions d'accès peuvent évoluer. Vous devez gérer les erreurs et vérifier les données reçues.

**Important :** dans les données Dott observées pendant la préparation, `station_information` et `station_status` décrivent notamment des points virtuels et ne doivent pas être interprétés automatiquement comme des stations physiques avec des vélos en station. Le flux `free_bike_status` est la source principale pour les véhicules géolocalisés.

### Open-Meteo
- Documentation : https://open-meteo.com/en/docs
- API actuelle : https://api.open-meteo.com/v1/forecast

L'accès public de base ne nécessite pas de clé API, sous réserve des conditions d'utilisation et limites applicables. Respecter les conditions de licence et d'attribution.

## 3. Choix technologique du tableau de bord

Le développement du tableau de bord est obligatoire, mais le choix de la technologie est libre entre deux options.

### Option A – Python

- Streamlit : interface et composants interactifs ;
- Pandas : manipulation des données ;
- Plotly : graphiques interactifs ;
- Folium ou PyDeck : cartographie interactive.

### Option B – JavaScript

- React : interface utilisateur ;
- JavaScript : langage de développement (TypeScript facultatif) ;
- Recharts : graphiques interactifs ;
- React Leaflet : cartographie interactive.

Les deux options sont équivalentes dans l'évaluation. Vous choisissez une seule technologie.

Dans les deux cas, le tableau de bord doit consommer les données du backend FastAPI et respecter les mêmes exigences fonctionnelles : KPI, graphiques, carte interactive, filtres et actualisation des données.

### Prérequis

- Python 3.11 ou supérieur recommandé ;
- Git ;
- Connexion Internet ;
- VS Code ou autre éditeur ;
- Node.js uniquement si vous choisissez React.



## 4. Démarrage rapide

### Linux / macOS

```bash
git clone <URL_DU_DEPOT_FORK>
cd efrei-real-time-urban-mobility-starter

python3 -m venv .venv
source .venv/bin/activate

pip install -r requirements.txt
python -m starter.main
```

### Windows PowerShell

```powershell
git clone <URL_DU_DEPOT_FORK>
cd efrei-real-time-urban-mobility-starter

py -m venv .venv
.venv\Scripts\Activate.ps1

pip install -r requirements.txt
python -m starter.main
```

Le programme doit afficher un aperçu des véhicules Dott et les conditions météo actuelles de Paris.

## 5. Structure du dépôt

```text
starter/
  api/
    dott_api.py
    weather_api.py
  main.py
data/
  sample.json
frontend/
backend/
data_pipeline/
database/
tests/
k8s/
monitoring/
docs/
```

Les dossiers `frontend`, `backend`, `data_pipeline`, `database`, `tests`, `k8s` et `monitoring` contiennent des points de repère : ils sont à compléter par vos soins.

## 6. Données d'exemple

`data/sample.json` contient un petit jeu **fictif** servant à comprendre la structure possible des données. Il ne doit pas être présenté comme un relevé réel de l'API.

Les données réelles doivent être récupérées depuis les sources API. Pour le développement, vous pouvez également utiliser des fixtures de test contrôlées.

## 7. Repères de qualité des données

Pour les véhicules, examiner notamment :
- `bike_id` : identifiant du véhicule ;
- `vehicle_type_id` : type de véhicule ;
- `lat`, `lon` : coordonnées ;
- `current_fuel_percent` : valeur d'énergie/carburant fournie par le flux ;
- `current_range_meters` : autonomie estimée en mètres ;
- `is_disabled`, `is_reserved` : indicateurs d'état ;
- `last_reported` : date de dernière remontée.

Ne pas supposer que toutes les valeurs sont présentes, valides ou actualisées. Contrôler les bornes, les valeurs nulles, les doublons et la fraîcheur des données.

Conversions courantes à vérifier :
- pourcentage : `current_fuel_percent * 100` si la valeur source est comprise entre 0 et 1 ;
- autonomie en km : `current_range_meters / 1000`.

La notion de « disponible » doit être définie et définie et documentée par vos soins. La combinaison `not is_disabled and not is_reserved` est une règle métier simplifiée, pas une garantie de disponibilité commerciale.

## 8. Règles de travail

- Travail individuel.
- Vous travaillez sur votre fork et votre propre dépôt.
- Ne jamais committer de mot de passe, token, clé ou fichier `.env`.
- Documenter les choix d'architecture.
- Les données affichées dans l'application doivent provenir du backend et des bases de données, pas de valeurs codées en dur.
- Respecter les limites et conditions d'utilisation des API publiques.

## 9. Documentation complémentaire

- Dott / GBFS : https://gbfs.org/
- Open-Meteo : https://open-meteo.com/en/docs
- FastAPI : https://fastapi.tiangolo.com/
- Streamlit : https://docs.streamlit.io/
- Plotly : https://plotly.com/python/
- Folium : https://python-visualization.github.io/folium/
- React : https://react.dev/
- Recharts : https://recharts.org/
- React Leaflet : https://react-leaflet.js.org/
- PostgreSQL : https://www.postgresql.org/docs/
- Apache Cassandra : https://cassandra.apache.org/doc/
- Jenkins : https://www.jenkins.io/doc/
- SonarQube : https://docs.sonarsource.com/
- Docker : https://docs.docker.com/
- Kubernetes : https://kubernetes.io/docs/
- Prometheus : https://prometheus.io/docs/
- Grafana : https://grafana.com/docs/

---

**EFREI – Starter Kit pédagogique.** Le sujet détaillé, les critères d'acceptation, les livrables et le barème seront communiqués dans le cahier des charges du TP.

