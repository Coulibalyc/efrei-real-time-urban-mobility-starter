# Mise en production : 2 VM (dev + prod) avec Docker Compose

## L'idée

| VM | Rôle | Contenu |
|---|---|---|
| `tp-cicd` (dev) | développement, CI/CD, recette | code (repo Git), Jenkins, SonarQube, K3s + Cassandra x3, Grafana |
| `tp-cicd-prod` (prod) | **production** | **uniquement Docker + `~/prod/docker-compose.yml` + `~/prod/.env`** |

En prod, on ne construit rien et il n'y a pas de code source : `docker-compose.yml` lance les images **déjà validées** par Jenkins (tests, couverture, Quality Gate) et publiées sur Docker Hub (`tito2025/urban-mobility-*:<build>-<commit>`).

Chemin complet : `git push main` → Jenkins (VM dev) → tests → SonarQube → build → Docker Hub → **SSH vers la VM prod** → `docker compose pull && up -d` → vérification `/api/health`.

Pourquoi ce `docker-compose.yml` est « de prod » : images versionnées (rollback = ancien tag), `restart: always`, healthchecks + ordre de démarrage, bases de données sans port exposé (réseaux séparés), limites mémoire/CPU, rotation des logs, volumes persistants, mot de passe uniquement dans `.env` sur la VM de prod.

---

## 1. Faire de la place sur le Mac (16 Go)

Sur le **Mac** :
```bash
multipass stop tp-cicd
multipass set local.tp-cicd.memory=8G       # la VM de dev passe de 10 à 8 Go
multipass start tp-cicd
```
Avec 8 Go, la VM de dev ne peut pas tout faire tourner en même temps. Si un pod reste `Pending`, arrête SonarQube après le Quality Gate (`docker stop sonarqube`) ou mets K3s en pause (`sudo /usr/local/bin/k3s-killall.sh`, relance avec `sudo systemctl start k3s`).

## 2. Créer la VM de prod

Sur le **Mac** :
```bash
multipass launch 24.04 --name tp-cicd-prod --cpus 2 --memory 4G --disk 20G
multipass list                    # note l'IPv4 de tp-cicd-prod = IP_PROD (ex. 192.168.252.3)
```

## 3. Installer Docker dans la VM de prod

```bash
multipass shell tp-cicd-prod
sudo apt update && sudo apt upgrade -y
curl -fsSL https://get.docker.com | sudo sh
docker --version && docker compose version
```

## 4. Créer l'utilisateur `deploy` et le dossier de prod (VM prod)

Toujours dans `tp-cicd-prod` :
```bash
sudo adduser --disabled-password --gecos "" deploy
sudo usermod -aG docker deploy                 # deploy peut lancer docker compose
sudo mkdir -p /home/deploy/prod /home/deploy/.ssh
sudo chown -R deploy:deploy /home/deploy/prod /home/deploy/.ssh
sudo chmod 700 /home/deploy/.ssh
```

## 5. Créer le `.env` de prod (VM prod)

Le tag à utiliser se trouve sur hub.docker.com → `tito2025/urban-mobility-backend` → *Tags* (ex. `7-a1b2c3d`).

```bash
sudo -u deploy tee /home/deploy/prod/.env > /dev/null <<'EOF'
DOCKERHUB_USER=tito2025
IMAGE_TAG=7-a1b2c3d
POSTGRES_PASSWORD=MotDePasseProd2026
DASHBOARD_PORT=8501
API_PORT=8000
INGEST_INTERVAL_SECONDS=300
LOG_LEVEL=INFO
EOF
sudo chmod 600 /home/deploy/prod/.env          # seul deploy peut lire le mot de passe
sudo ls -la /home/deploy/prod
```
Remplace `IMAGE_TAG` par ton vrai tag, et choisis un mot de passe **alphanumérique** (sans `@ : / #`).

## 6. Clé SSH : Jenkins (VM dev) → VM prod

Dans la **VM de dev** (`multipass shell tp-cicd`) :
```bash
ssh-keygen -t ed25519 -f ~/prod_deploy_key -N "" -C "jenkins-prod"
cat ~/prod_deploy_key.pub                      # copie cette ligne
```

Dans la **VM de prod** (`multipass shell tp-cicd-prod`), colle la clé publique :
```bash
echo "COLLE_ICI_LA_LIGNE_ssh-ed25519_..." | sudo tee /home/deploy/.ssh/authorized_keys
sudo chown deploy:deploy /home/deploy/.ssh/authorized_keys
sudo chmod 600 /home/deploy/.ssh/authorized_keys
```

Retour dans la **VM de dev**, test (remplace IP_PROD) :
```bash
ssh -i ~/prod_deploy_key deploy@IP_PROD "docker ps && ls ~/prod"
cat ~/prod_deploy_key                          # clé PRIVÉE, pour Jenkins
```

Dans Jenkins → *Manage Jenkins → Credentials → Add* :
- Kind : **SSH Username with private key**, ID : `prod-ssh`, Username : `deploy`
- Private Key → *Enter directly* → colle **toute** la clé, de `-----BEGIN` à `-----END OPENSSH PRIVATE KEY-----`, **avec une ligne vide à la fin** (sinon erreur `invalid format`).

Garde `~/prod_deploy_key` pour l'étape 8, puis supprime-la : `rm ~/prod_deploy_key`.

## 7. Mettre à jour le dépôt (VM dev)

Sur le **Mac** : télécharge le nouveau `tp-cicd-projet.zip` puis
```bash
multipass transfer ~/Downloads/tp-cicd-projet.zip tp-cicd:/home/ubuntu/
```

Dans la **VM de dev** :
```bash
cd ~/efrei-real-time-urban-mobility-starter
git checkout dev
git mv docker-compose.yml docker-compose.dev.yml      # (si pas déjà fait) l'ancien compose = dev
unzip -o ~/tp-cicd-projet.zip docker-compose.yml docker-compose.dev.yml .env.prod.example \
      Jenkinsfile docs/PRODUCTION.md docs/GUIDE_TP.md docs/DOCUMENTATION.md
sed -i 's/TON_USER_DOCKERHUB/tito2025/g' Jenkinsfile
sed -i "s/IP_VM_PROD/IP_PROD/" Jenkinsfile             # remplace IP_PROD par la vraie IP, ex. 192.168.252.3
git diff Jenkinsfile        # si tu avais changé DEPLOY_HOST, remets ta valeur
git add -A && git commit -m "feat(prod): VM de prod dédiée, docker-compose de production, stage Jenkins main"
git push origin dev
```

## 8. Premier lancement de la prod (à la main, pour comprendre)

Depuis la **VM de dev**, on envoie **seulement** le compose sur la prod (avec la clé de l'étape 6) :
```bash
scp -i ~/prod_deploy_key docker-compose.yml deploy@IP_PROD:~/prod/
rm ~/prod_deploy_key                # la clé n'est plus utile : Jenkins a sa copie (prod-ssh)
```
Variante sans clé, depuis le **Mac** : télécharge `docker-compose.yml` puis
`multipass transfer ~/Downloads/docker-compose.yml tp-cicd-prod:/home/ubuntu/` et dans la VM prod `sudo cp ~/docker-compose.yml /home/deploy/prod/ && sudo chown deploy:deploy /home/deploy/prod/docker-compose.yml`.

Dans la **VM de prod** :
```bash
sudo -iu deploy
cd ~/prod && ls -la                 # uniquement docker-compose.yml et .env
docker compose config | grep image: # les images Docker Hub et le tag
docker compose pull
docker compose up -d
docker compose ps                   # attendre "healthy" (Cassandra ≈ 1-2 min)
docker compose logs -f pipeline     # "Snapshot OK" puis Ctrl+C
exit
```

**Vérifier dans Safari** : dashboard `http://IP_PROD:8501`, API `http://IP_PROD:8000/docs`.

## 9. Fusionner dev dans main (VM dev)

```bash
git checkout main
git pull origin main
git merge --no-ff dev -m "release: v1.0.0"
git tag -a v1.0.0 -m "Première version de production"
git push origin main --tags
git checkout dev
```

## 10. Job Jenkins de production

1. Jenkins → *New Item* → `urban-mobility-prod` → **Copy from** `urban-mobility` → OK.
2. *Branches to build* : `*/main`. Save → **Build Now**.

Sur `main` : Checkout → Tests → SonarQube → Quality Gate → Build → Docker Hub → **Production (docker compose)**. Les étapes Kubernetes sont grisées (réservées à `dev`).
L'étape de prod se connecte en SSH à `tp-cicd-prod`, copie `docker-compose.yml`, met le nouveau tag dans `.env`, fait `docker compose pull && up -d` puis vérifie `/api/health`.

Ensuite, chaque `git push origin main` met la prod à jour automatiquement.

## 11. Mise à jour et retour arrière (VM prod)

```bash
sudo -iu deploy
cd ~/prod
grep IMAGE_TAG .env                                  # version en production
sed -i 's/^IMAGE_TAG=.*/IMAGE_TAG=6-ancien12/' .env  # tag précédent (liste sur Docker Hub)
docker compose up -d && docker compose ps
```

## À montrer au professeur

1. `multipass list` : les 2 VM (dev et prod) avec leurs IP.
2. Sur la VM prod : `sudo ls -la /home/deploy/prod` → seulement `docker-compose.yml` et `.env` (pas de code).
3. Le contenu de `docker-compose.yml` (images Docker Hub, tag, healthchecks, réseaux, restart, limites).
4. `sudo -iu deploy docker compose -f ~/prod/docker-compose.yml ps` → tout `Up (healthy)`.
5. Jenkins `urban-mobility-prod` vert avec l'étape « Production (docker compose) », et le tag sur Docker Hub.
6. Le dashboard de prod dans Safari avec le filtre « batterie < 20 % ».

Note : en prod Compose, Cassandra a un seul nœud (RF=1) pour tenir dans 4 Go. La réplication RF=3 sur 3 nœuds et les tests ONE/QUORUM/ALL sont démontrés sur le cluster K3s de la VM de dev.

## Dépannage

| Problème | Solution |
|---|---|
| `invalid format` sur la clé dans Jenkins | recoller la clé privée complète avec une ligne vide à la fin |
| `Permission denied (publickey)` | vérifier `/home/deploy/.ssh/authorized_keys` sur la VM prod (propriétaire deploy, droits 600) et le username `deploy` du credential `prod-ssh` |
| `permission denied ... docker.sock` | `sudo usermod -aG docker deploy` sur la VM prod (puis nouvelle connexion) |
| `IMAGE_TAG manquant` / `POSTGRES_PASSWORD manquant` | le `.env` n'est pas dans `~/prod` ou la ligne est vide |
| `manifest unknown` au pull | le tag n'existe pas sur Docker Hub : copier un tag exact depuis l'onglet *Tags* |
| Conteneur `cassandra` redémarre (`OOMKilled`) | VM prod trop petite : `multipass stop tp-cicd-prod && multipass set local.tp-cicd-prod.memory=5G && multipass start tp-cicd-prod` |
