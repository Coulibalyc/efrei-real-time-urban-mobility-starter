# Guide pas à pas — TP CI/CD « Real-Time Urban Mobility Intelligence »

> Pour : Mac Apple Silicon (M5) + VM Ubuntu 24.04 arm64 avec **Multipass**.
> Tout le TP tourne **dans la VM** `tp-cicd`. Le Mac sert seulement à ouvrir le navigateur.
>
> 🌐 **Ouvre les URL de la VM (`http://IP_VM...`) avec Safari.** Sur ton Mac, Chrome passe par un proxy qui bloque l'IP de la VM.

---

## 0. Vue d'ensemble : ce qu'on construit

```
  Ton Mac (navigateur)
        │  http://IP_VM ...
        ▼
┌──────────────────────────── VM Ubuntu "tp-cicd" ─────────────────────────────┐
│                                                                              │
│  Docker                                  K3s (Kubernetes léger)              │
│  ┌──────────┐  ┌───────────┐             namespace "mobility"                │
│  │ Jenkins  │  │ SonarQube │             ┌─────────┐ ┌─────────┐ ┌─────────┐ │
│  │  :8080   │  │   :9000   │   SSH +     │frontend │ │ backend │ │pipeline │ │
│  └────┬─────┘  └───────────┘   kubectl   │Streamlit│ │ FastAPI │ │  ETL    │ │
│       │ tests, analyse, build ──────────▶└─────────┘ └────┬────┘ └──┬───┬──┘ │
│       │ push images                                 ┌─────▼────┐    │   │    │
│       ▼                                             │PostgreSQL│◀───┘   │    │
│   Docker Hub ──── images pull ───────────────────▶  └──────────┘ ┌──────▼──┐ │
│                                                                  │Cassandra│ │
│                                         namespace "monitoring"   │ x3 RF=3 │ │
│                                         Prometheus + Grafana     └─────────┘ │
└──────────────────────────────────────────────────────────────────────────────┘
```

Le chemin complet qu'on doit démontrer :
**git push → Jenkins → tests + couverture → SonarQube (Quality Gate) → build Docker → Docker Hub → déploiement K3s → vérification.**

Ce que je t'ai déjà préparé (dans le zip) :

| Dossier / fichier | Rôle |
|---|---|
| `data_pipeline/` | ETL : collecte Dott + Open-Meteo, nettoyage, chargement PostgreSQL + Cassandra |
| `backend/` | API FastAPI (KPI, filtres, stats, historique, `/api/health`, `/metrics`) |
| `frontend/` | Dashboard Streamlit (8 KPI, carte, 5 graphiques, filtres, actualisation) |
| `common/` | Configuration + schéma PostgreSQL partagés |
| `tests/` | 57 tests pytest, couverture ≈ 96 % |
| `*/Dockerfile`, `docker-compose.dev.yml` | Images Docker + lancement local (dev) |
| `docker-compose.yml`, `.env.prod.example` | **Production** avec les images Docker Hub (voir `docs/PRODUCTION.md`) |
| `jenkins/` | Image Jenkins + docker compose Jenkins/SonarQube |
| `Jenkinsfile`, `sonar-project.properties` | Pipeline CI/CD + config Sonar |
| `k8s/` | Manifests Kubernetes (app + Cassandra StatefulSet 3 nœuds) |
| `monitoring/` | Prometheus/Grafana (valeurs Helm, ServiceMonitors, dashboard) |
| `scripts/cassandra_tests.sh` | Les 5 scénarios ONE / QUORUM / ALL |
| `docs/DOCUMENTATION.md` | La documentation à rendre (à relire et compléter) |

> ⚠️ Lis le code et comprends-le : le cahier des charges dit que tu dois pouvoir l'expliquer à l'oral.

**Règle d'or sécurité** : aucun mot de passe/token dans Git. Les secrets vont dans `.env` (ignoré par Git), dans les *Credentials* Jenkins ou dans un *Secret* Kubernetes créé à la main.

---

## Étape 1 — Agrandir la VM

**Pourquoi** : Jenkins + SonarQube + K3s + 3 Cassandra + Prometheus ne tiennent pas dans 4 Go.

Sur le **Mac** (Terminal) :

```bash
# Combien de RAM a ton Mac ?
sysctl -n hw.memsize | awk '{print $1/1024/1024/1024 " Go"}'

multipass stop tp-cicd
multipass set local.tp-cicd.cpus=4
multipass set local.tp-cicd.memory=10G     # Mac 16 Go -> 10G ; Mac 24 Go ou + -> 14G
multipass set local.tp-cicd.disk=60G       # le disque peut seulement grandir
multipass start tp-cicd
multipass info tp-cicd                     # note l'IPv4 : c'est IP_VM (ex. 192.168.64.5)
```

**Vérifier** : `multipass info tp-cicd` affiche 4 CPU, ~10 Go de mémoire, ~60 Go de disque.

> Astuce : avec 10 Go, arrête SonarQube (`docker stop sonarqube`) pendant les tests Cassandra, et relance-le avant un build Jenkins.

---

## Étape 2 — Installer les outils dans la VM

```bash
multipass shell tp-cicd          # tu es maintenant DANS la VM (prompt ubuntu@tp-cicd)
```

Toutes les commandes suivantes se tapent **dans la VM**, sauf mention « sur le Mac ».

```bash
# Paquets de base
sudo apt update && sudo apt upgrade -y
sudo apt install -y git python3-venv python3-pip curl unzip jq

# Docker (script officiel)
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
newgrp docker                    # ou : exit puis multipass shell tp-cicd

# Réglage noyau requis par SonarQube (Elasticsearch)
echo "vm.max_map_count=524288" | sudo tee /etc/sysctl.d/99-sonarqube.conf
sudo sysctl --system
```

**Vérifier** :
```bash
docker run --rm hello-world      # doit afficher "Hello from Docker!"
python3 --version                # 3.12.x
```

---

## Étape 3 — Fork GitHub et récupération du projet

**Pourquoi** : le cahier des charges exige TON fork et la branche `dev`.

1. Sur github.com, ouvre https://github.com/Santoudllo/efrei-real-time-urban-mobility-starter et clique **Fork** (décoche « Copy the main branch only » pour garder `dev`).
2. Dans la VM, configure Git et une clé SSH pour GitHub :

```bash
git config --global user.name  "Ton Nom"
git config --global user.email "ton-email-github"
ssh-keygen -t ed25519 -C "vm-tp-cicd" -f ~/.ssh/id_ed25519 -N ""
cat ~/.ssh/id_ed25519.pub
```
Copie la clé affichée dans GitHub → *Settings → SSH and GPG keys → New SSH key*.

```bash
ssh -T git@github.com            # "Hi <toi>! You've successfully authenticated"
git clone git@github.com:TON_USER_GITHUB/efrei-real-time-urban-mobility-starter.git
cd efrei-real-time-urban-mobility-starter
git checkout dev
git remote -v                    # origin doit pointer vers TON fork
```

3. Copie mes fichiers dans ton dépôt. Télécharge `tp-cicd-projet.zip` sur ton Mac (dans `~/Downloads`), puis **sur le Mac** :

```bash
multipass transfer ~/Downloads/tp-cicd-projet.zip tp-cicd:/home/ubuntu/
```

Puis **dans la VM** :

```bash
cd ~/efrei-real-time-urban-mobility-starter
unzip -o ~/tp-cicd-projet.zip -d .     # écrase les fichiers du starter par les versions complétées
git status                             # tu vois les nouveaux fichiers
```

4. Remplace `TON_USER_DOCKERHUB` partout par ton identifiant Docker Hub :

```bash
grep -rl TON_USER_DOCKERHUB . --exclude-dir=.git | xargs sed -i 's/TON_USER_DOCKERHUB/ton-user-dockerhub/g'
```

5. Premier commit (fais des commits clairs, c'est noté) :

```bash
git add .
git commit -m "feat: ETL, API FastAPI, dashboard Streamlit, tests, Docker, Jenkins, K8s"
git push origin dev
```

---

## Étape 4 — Tester le code en local (sans Docker)

**Pourquoi** : on vérifie que les tests passent AVANT d'automatiser. C'est exactement ce que Jenkins refera.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pytest --cov --cov-report=term --cov-report=xml:coverage.xml --junitxml=test-results.xml
```

**Vérifier** : `57 passed` et `Required test coverage of 80.0% reached. Total coverage: ~96 %`.

Ce que testent les tests :
- `test_transform.py` : conversions (batterie 0-1 → %, mètres → km), valeurs nulles, doublons, coordonnées hors Paris, règle « disponible » ;
- `test_pipeline.py` : chargement PostgreSQL (SQLite en mémoire pour les tests), écriture Cassandra (session simulée), pannes d'API ;
- `test_api.py` : chaque endpoint, les filtres, les erreurs 422/404/503, `/metrics` ;
- `test_frontend_client.py` : paramètres de filtre, couleurs batterie, fiche de détail.

Vérifie aussi que les vraies API répondent :
```bash
python -m starter.main
```

---

## Étape 5 — Lancer l'application avec Docker Compose

**Pourquoi** : valider les Dockerfiles et voir le dashboard avec de vraies données avant Kubernetes.

```bash
cp .env.example .env
nano .env                          # mets un vrai POSTGRES_PASSWORD (le .env n'est jamais commité)
docker compose -f docker-compose.dev.yml up -d --build
docker compose -f docker-compose.dev.yml ps   # attendre que cassandra soit "healthy" (~1-2 min)
docker compose -f docker-compose.dev.yml logs -f pipeline    # tu dois voir "Snapshot OK : {...}"  (Ctrl+C pour sortir)
```

**Vérifier** depuis le **Mac** (remplace IP_VM) :
- API : `http://IP_VM:8000/docs` (Swagger) et `http://IP_VM:8000/api/kpis`
- Dashboard : `http://IP_VM:8501` → active « Uniquement batterie < 20 % » : le cas d'usage du sujet.

Quand c'est bon, libère la mémoire :
```bash
docker compose -f docker-compose.dev.yml down   # (ajoute -v pour effacer aussi les données)
```

---

## Étape 6 — Installer Jenkins et SonarQube (dans Docker)

```bash
cd ~/efrei-real-time-urban-mobility-starter/jenkins
docker compose up -d --build       # 3-5 min la première fois
docker compose ps
```

### 6.1 Jenkins
- Ouvre `http://IP_VM:8080` sur le Mac.
- Mot de passe initial :
  ```bash
  docker exec jenkins cat /var/jenkins_home/secrets/initialAdminPassword
  ```
- Choisis **« Install suggested plugins »** (mes plugins sont déjà inclus), crée ton compte admin.

### 6.2 SonarQube
- Ouvre `http://IP_VM:9000` (2-3 min de démarrage). Login `admin` / `admin`, change le mot de passe.
- **Token** : clic sur ton avatar → *My Account → Security → Generate Token* (type *Global Analysis Token*). Copie-le.
- **Webhook vers Jenkins** (pour que Jenkins connaisse le résultat du Quality Gate) :
  *Administration → Configuration → Webhooks → Create* : nom `jenkins`, URL `http://jenkins:8080/sonarqube-webhook/`.
- **Quality Gate** : *Quality Gates → Create* → nom `TP-CICD`, puis *Add Condition* sur **Overall Code** :
  | Métrique | Opérateur | Valeur |
  |---|---|---|
  | Coverage | is less than | 80 |
  | Duplicated Lines (%) | is greater than | 3 |
  | Reliability Rating | is worse than | A |
  | Security Rating | is worse than | A |

  Puis *Set as Default*.

### 6.3 Relier Jenkins à SonarQube
Dans Jenkins → *Manage Jenkins* :
1. *Credentials → System → Global → Add Credentials* : **Secret text**, Secret = token Sonar, ID = `sonar-token`.
2. *System → SonarQube servers* : coche *Environment variables*, *Add SonarQube* : Name `sonarqube`, URL `http://sonarqube:9000`, token `sonar-token`. Save.
3. *Tools → SonarQube Scanner installations → Add* : Name `SonarScanner`, coche *Install automatically*. Save.

---

## Étape 7 — Docker Hub

1. Crée un compte sur hub.docker.com.
2. *Account settings → Personal access tokens → Generate* : accès **Read & Write**. Copie le token.
3. Jenkins → *Credentials → Add* : **Username with password**, Username = ton identifiant Docker Hub, Password = le token, ID = `dockerhub-creds`.

Les dépôts `ton-user/urban-mobility-backend`, `-pipeline`, `-frontend` seront créés automatiquement au premier push.

---

## Étape 8 — Installer K3s (le « serveur Kubernetes »)

**Pourquoi** : K3s est un Kubernetes complet mais léger. Ici la VM joue le rôle du serveur distant : Jenkins s'y connecte en **SSH** comme il le ferait avec un VPS.

```bash
curl -sfL https://get.k3s.io | sh -s - --write-kubeconfig-mode 644
echo 'export KUBECONFIG=/etc/rancher/k3s/k3s.yaml' >> ~/.bashrc && source ~/.bashrc
kubectl get nodes                  # 1 nœud "Ready"
kubectl get storageclass           # "local-path (default)" = stockage persistant
```

### 8.1 Utilisateur de déploiement (cible SSH de Jenkins)
```bash
sudo adduser --disabled-password --gecos "" deploy
sudo mkdir -p /home/deploy/.kube /home/deploy/.ssh
sudo cp /etc/rancher/k3s/k3s.yaml /home/deploy/.kube/config
# clé SSH dédiée à Jenkins
ssh-keygen -t ed25519 -f ~/jenkins_deploy_key -N "" -C "jenkins-deploy"
sudo cp ~/jenkins_deploy_key.pub /home/deploy/.ssh/authorized_keys
sudo chown -R deploy:deploy /home/deploy/.kube /home/deploy/.ssh
sudo chmod 700 /home/deploy/.ssh && sudo chmod 600 /home/deploy/.ssh/authorized_keys
# test
ssh -i ~/jenkins_deploy_key deploy@localhost kubectl get nodes
cat ~/jenkins_deploy_key           # clé privée, à copier dans Jenkins puis à supprimer
```

Jenkins → *Credentials → Add* : **SSH Username with private key**, ID = `deploy-ssh`, Username = `deploy`, *Private Key → Enter directly* → colle la clé privée. Ensuite : `rm ~/jenkins_deploy_key`.

### 8.2 Créer le Secret Kubernetes (à la main, jamais dans Git)
```bash
kubectl apply -f k8s/app/namespace.yaml
PG_PASS='choisis-un-mot-de-passe-solide'
kubectl -n mobility create secret generic mobility-secrets \
  --from-literal=POSTGRES_PASSWORD="$PG_PASS" \
  --from-literal=DATABASE_URL="postgresql+psycopg://mobility:$PG_PASS@postgres:5432/mobility"
unset PG_PASS
kubectl -n mobility get secrets
```

---

## Étape 9 — Créer le job Jenkins et lancer le pipeline

1. Jenkins → *New Item* → nom `urban-mobility` → **Pipeline** → OK.
2. Section *Pipeline* : *Definition* = **Pipeline script from SCM**, SCM = Git,
   Repository URL = `https://github.com/TON_USER_GITHUB/efrei-real-time-urban-mobility-starter.git`
   (dépôt public ; s'il est privé, ajoute un credential GitHub), Branch = `*/dev`, Script Path = `Jenkinsfile`.
3. Save → **Build Now**.

Les étapes (visibles dans *Stage View*) :

| Étape | Ce qui se passe |
|---|---|
| Checkout | récupère `dev` depuis ton fork, calcule le tag `NUMÉRO-COMMIT` (ex. `12-a1b2c3d`) |
| Préparation | venv + `pip install -r requirements-dev.txt` |
| Tests | pytest + rapport JUnit + couverture (échoue si < 80 %) |
| Analyse SonarQube | envoie le code + `coverage.xml` à SonarQube |
| Quality Gate | attend le verdict ; **arrête le pipeline si Failed** |
| Build Docker | construit les 3 images (tag version + `latest`) |
| Publication Docker Hub | `docker push` |
| Déploiement Kubernetes | écrit le tag dans les manifests, `scp` + `kubectl apply` via SSH |
| Vérification | `rollout status`, liste pods/services/volumes, `curl /api/health` |

> Le premier déploiement est long (≈ 10 min) : les 3 nœuds Cassandra démarrent **l'un après l'autre**.
> Suivre : `kubectl -n mobility get pods -w`

**Déclenchement automatique** : le Jenkinsfile contient `pollSCM('H/2 * * * *')` : après le 1er build, Jenkins regarde GitHub toutes les 2 min et relance tout seul à chaque `git push` (un webhook GitHub ne peut pas atteindre une VM locale).

**Vérifier** :
- Jenkins : tout est vert ;
- SonarQube `http://IP_VM:9000` : projet *urban-mobility*, Quality Gate **Passed**, Coverage ≥ 80 % ;
- Docker Hub : les 3 images avec le tag ;
- Dashboard en production : `http://IP_VM/` — API : `http://IP_VM/api/kpis` — Swagger : `http://IP_VM/docs`.

**Preuve que le Quality Gate bloque** (à montrer dans la vidéo) : commente temporairement un fichier de tests, pousse → couverture < 80 % → pipeline rouge à « Tests » / « Quality Gate », rien n'est déployé. Puis remets le test.

---

## Étape 10 — Vérifier le déploiement Kubernetes

```bash
kubectl -n mobility get pods,svc,pvc,endpoints,ingress -o wide
kubectl -n mobility describe deployment backend | grep -i image
kubectl -n mobility logs deploy/pipeline --tail=20
```

Ce que tu dois savoir expliquer :
- **Deployment** (backend, frontend, pipeline) = sans état, remplaçable ; **StatefulSet** (postgres, cassandra) = identité stable + un volume par pod.
- **Service** = adresse stable ; le service `cassandra` est *headless* (DNS `cassandra-0.cassandra`…).
- **ConfigMap** = config non sensible ; **Secret** = mots de passe (créé à la main).
- **Probes** : *readiness* (reçoit du trafic ?) et *liveness* (redémarrer ?).
- **resources** requests/limits et `restartPolicy: Always`.

### Mise à jour et retour arrière (rollback)
```bash
kubectl -n mobility rollout history deployment/backend           # liste des versions (CHANGE-CAUSE = build Jenkins)
kubectl -n mobility rollout undo deployment/backend              # revenir à la version précédente
kubectl -n mobility rollout undo deployment/backend --to-revision=2
kubectl -n mobility rollout status deployment/backend
```
Autre option : `kubectl -n mobility set image deployment/backend backend=ton-user/urban-mobility-backend:<ancien-tag>`.

---

## Étape 11 — Cassandra : réplication RF=3 et tests de cohérence

**Notions** :
- **RF (Replication Factor) = 3** : chaque donnée est **stockée** sur 3 nœuds. C'est un choix de *stockage* (keyspace).
- **CL (Consistency Level)** : combien de réplicas doivent **répondre** pour qu'UNE requête réussisse. C'est un choix *par requête*.
  ONE = 1 réponse, QUORUM = 2 (majorité de 3), ALL = 3.
- Lecture garantie à jour si **R + W > RF** (ex. QUORUM + QUORUM : 2 + 2 > 3).

Lance les scénarios **un par un** et observe (tout est enregistré dans `docs/cassandra-results.log`) :

```bash
cd ~/efrei-real-time-urban-mobility-starter
docker stop sonarqube                  # si ta VM a 10 Go : libère de la RAM
./scripts/cassandra_tests.sh setup     # keyspace RF=3 + table de test
./scripts/cassandra_tests.sh topology  # 3 nœuds UN, Owns 100 %, 3 réplicas par clé
./scripts/cassandra_tests.sh s1        # cluster sain     : ONE ✅ QUORUM ✅ ALL ✅
./scripts/cassandra_tests.sh s2        # 1 nœud arrêté    : ONE ✅ QUORUM ✅ ALL ❌
./scripts/cassandra_tests.sh s3        # retour du nœud   : réintégration + repair, données convergées
./scripts/cassandra_tests.sh s4        # 2 nœuds arrêtés  : ONE ✅ QUORUM ❌ ALL ❌
./scripts/cassandra_tests.sh s5        # écriture ONE puis lectures ONE/QUORUM/ALL
./scripts/cassandra_tests.sh restore   # retour à 3 nœuds
docker start sonarqube
```

Comment on « arrête un nœud » : `kubectl scale statefulset cassandra --replicas=2` supprime le pod `cassandra-2` mais **garde son volume** ; les autres le voient `DN` (Down) dans `nodetool status`. En revenant à 3, il reprend son volume et rejoint l'anneau.

Pour chaque scénario, note dans `docs/DOCUMENTATION.md` : commande, niveau de cohérence, état des nœuds, résultat, interprétation (le tableau est déjà prêt).

Commandes utiles à la main :
```bash
kubectl -n mobility exec -it cassandra-0 -- nodetool status
kubectl -n mobility exec -it cassandra-0 -- cqlsh
#   CONSISTENCY QUORUM;
#   SELECT bike_id, snapshot_ts, battery_pct FROM mobility.vehicle_snapshots LIMIT 5;
```

---

## Étape 12 — Monitoring Prometheus + Grafana

```bash
sudo snap install helm --classic
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo update
helm install monitoring prometheus-community/kube-prometheus-stack \
  -n monitoring --create-namespace -f monitoring/values-kube-prometheus.yaml
kubectl -n monitoring get pods -w      # attendre que tout soit Running (Ctrl+C)

kubectl apply -f monitoring/servicemonitors.yaml
kubectl apply -f monitoring/grafana-dashboard-configmap.yaml
# mot de passe admin Grafana :
kubectl -n monitoring get secret monitoring-grafana -o jsonpath='{.data.admin-password}' | base64 -d; echo
```

**Vérifier** : Grafana sur `http://IP_VM:30300` (login `admin`) → *Dashboards* → **Urban Mobility — Supervision technique** :
API/pipeline joignables, nœuds Cassandra prêts (x/3), âge de la dernière ingestion, requêtes/s, latence p95, erreurs 5xx, pods non prêts, redémarrages, CPU/mémoire par pod.

Test parlant pour la vidéo : lance `./scripts/cassandra_tests.sh s2` → le panneau « Nœuds Cassandra prêts » passe à 2/3 en orange.

> Dashboard **métier** (Streamlit) = pour l'exploitant de la flotte (batteries, carte).
> Supervision **technique** (Grafana) = pour l'équipe d'exploitation (services up, latence, ressources).

---

## Étape 13 — Documentation, preuves et vidéo

1. Complète `docs/DOCUMENTATION.md` (résultats Cassandra, liens Docker Hub, captures).
2. Captures à faire : Jenkins tout vert, SonarQube Passed + coverage, Docker Hub (tags), `kubectl get pods,svc,pvc`, dashboard (avec filtre < 20 %), Grafana, `nodetool status`.
3. Range-les dans `docs/captures/`, commit + push sur `dev`.
4. Vidéo 10 min : suis l'ordre de la section 7.2 du cahier des charges (architecture → dashboard → tests/Sonar → Jenkins + Docker Hub → K8s → Cassandra → Grafana).

> 📌 Point à signaler au formateur : le cahier des charges demande un déploiement sur **VPS/cloud**. Ici la VM locale joue ce rôle (déploiement par SSH comme un serveur distant). Vérifie avec lui que c'est accepté. Si besoin, il suffit de changer `DEPLOY_HOST` dans le Jenkinsfile vers l'IP d'un VPS ARM (et refaire l'étape 8 dessus).

---

## Étape 14 — Mise en production avec Docker Compose

Tout est expliqué dans **`docs/PRODUCTION.md`** : créer une 2e VM `tp-cicd-prod` (Docker + `docker-compose.yml` + `.env` uniquement), la relier à Jenkins en SSH (`prod-ssh`), fusionner `dev` dans `main` et créer le job Jenkins `urban-mobility-prod`.

---

## Dépannage rapide

| Symptôme | Solution |
|---|---|
| Étape Tests rouge alors que pytest passe : `duplicate element … __init__.py` dans `coverage.xml` | bug du plugin Coverage de Jenkins : `ignoreParsingErrors: true` sur `recordCoverage` + `*/__init__.py` exclu dans `.coveragerc` (déjà corrigé dans le zip) |
| Webhook SonarQube refusé / Quality Gate bloqué « pending » sur SonarQube récent | SonarQube refuse par défaut les webhooks vers une adresse locale : *Administration → Configuration → General Settings → Security* → désactiver la validation des URL de webhook locales, puis recréer le webhook `http://jenkins:8080/sonarqube-webhook/` |
| Push Docker Hub : `denied: requested access to the resource is denied` | `DOCKERHUB_USER` du Jenkinsfile différent du compte de `dockerhub-creds`, ou token créé en lecture seule (il faut *Read & Write*) |
| Déploiement : `Permission denied (publickey)` | tester depuis le conteneur : `docker exec -it jenkins ssh -i /chemin/cle deploy@host.docker.internal` ; vérifier `/home/deploy/.ssh/authorized_keys` (propriétaire `deploy`, droits 600) et que le credential `deploy-ssh` a bien le username `deploy` |
| Déploiement : `ssh: connect to host host.docker.internal port 22: Connection refused / timed out` | remplacer `DEPLOY_HOST` dans le Jenkinsfile par l'IP de la VM (ex. `192.168.252.2`) |
| Déploiement : `kubectl: The connection to the server localhost:8080 was refused` | le kubeconfig de `deploy` manque : refaire la copie de `/etc/rancher/k3s/k3s.yaml` vers `/home/deploy/.kube/config` (étape 8.1) |
| Pods backend/pipeline en `CrashLoopBackOff`, erreur de connexion PostgreSQL | mot de passe avec `@ : / #` : il casse `DATABASE_URL`. Recréer le Secret avec un mot de passe alphanumérique |
| Pod `Pending` | manque de RAM : `kubectl describe pod ...` ; arrête SonarQube ou augmente la VM |
| `cassandra-1` redémarre en boucle | attendre : un nœud ne démarre qu'après le précédent ; `kubectl logs cassandra-1` |
| SonarQube ne démarre pas | vérifier `sysctl vm.max_map_count` (524288) ; `docker logs sonarqube` |
| Quality Gate bloqué « pending » | webhook SonarQube → `http://jenkins:8080/sonarqube-webhook/` manquant |
| `permission denied` sur docker.sock dans Jenkins | le service jenkins doit avoir `user: root` (déjà dans le compose) |
| Jenkins : `Host key verification failed` | c'est géré par `StrictHostKeyChecking=accept-new` ; sinon tester `ssh deploy@host.docker.internal` depuis `docker exec -it jenkins bash` |
| Pipeline `ImagePullBackOff` | tag/utilisateur Docker Hub incorrect dans le Jenkinsfile ou image privée |
| Page de la VM inaccessible dans Chrome | utiliser **Safari** (Chrome passe par un proxy qui bloque l'IP de la VM) |
| IP de la VM changée après redémarrage | `multipass info tp-cicd` et utiliser la nouvelle IP |
