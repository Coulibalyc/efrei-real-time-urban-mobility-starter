// Pipeline CI/CD — Real-Time Urban Mobility Intelligence
// Credentials Jenkins attendus (aucune valeur secrète dans ce fichier) :
//   dockerhub-creds : Username/Password (identifiant Docker Hub + access token)
//   deploy-ssh      : SSH Username with private key (utilisateur "deploy" sur le serveur K3s)
// Serveur SonarQube déclaré dans Jenkins sous le nom "sonarqube".
pipeline {
    agent any

    options {
        timestamps()
        disableConcurrentBuilds()
        buildDiscarder(logRotator(numToKeepStr: '15'))
    }

    // Déclenchement : Jenkins vérifie le dépôt toutes les 2 min (la VM n'est pas
    // joignable depuis GitHub, donc pas de webhook).
    triggers { pollSCM('H/2 * * * *') }

    environment {
        DOCKERHUB_USER = 'tito2025'          // <-- à remplacer
        DEPLOY_HOST    = 'host.docker.internal'        // serveur K3s (ici la VM elle-même)
        DEPLOY_USER    = 'deploy'
        NAMESPACE      = 'mobility'
        IMAGE_PREFIX   = "${DOCKERHUB_USER}/urban-mobility"
    }

    stages {
        stage('Checkout') {
            steps {
                checkout scm
                script {
                    env.GIT_SHORT = sh(script: 'git rev-parse --short HEAD', returnStdout: true).trim()
                    env.IMAGE_TAG = "${env.BUILD_NUMBER}-${env.GIT_SHORT}"   // tag traçable
                }
                echo "Version construite : ${env.IMAGE_TAG}"
            }
        }

        stage('Préparation') {
            steps {
                sh '''
                    python3 -m venv .venv
                    . .venv/bin/activate
                    pip install --quiet --upgrade pip
                    pip install --quiet -r requirements-dev.txt
                '''
            }
        }

        stage('Tests') {
            steps {
                sh '''
                    . .venv/bin/activate
                    pytest --cov --cov-report=xml:coverage.xml --junitxml=test-results.xml
                '''
            }
            post {
                always {
                    junit 'test-results.xml'
                    recordCoverage(tools: [[parser: 'COBERTURA', pattern: 'coverage.xml']], ignoreParsingErrors: true)
                }
            }
        }

        stage('Analyse SonarQube') {
            steps {
                script {
                    def scanner = tool 'SonarScanner'
                    withSonarQubeEnv('sonarqube') {
                        sh "${scanner}/bin/sonar-scanner -Dsonar.projectVersion=${env.IMAGE_TAG}"
                    }
                }
            }
        }

        stage('Quality Gate') {
            steps {
                // Le pipeline s'arrête ici si le Quality Gate est "Failed"
                timeout(time: 10, unit: 'MINUTES') {
                    waitForQualityGate abortPipeline: true
                }
            }
        }

        stage('Build Docker') {
            steps {
                sh '''
                    for c in backend pipeline frontend; do
                      case $c in
                        backend)  f=backend/Dockerfile ;;
                        pipeline) f=data_pipeline/Dockerfile ;;
                        frontend) f=frontend/Dockerfile ;;
                      esac
                      docker build -f $f \
                        --label org.opencontainers.image.revision=$GIT_COMMIT \
                        -t $IMAGE_PREFIX-$c:$IMAGE_TAG -t $IMAGE_PREFIX-$c:latest .
                    done
                '''
            }
        }

        stage('Publication Docker Hub') {
            steps {
                withCredentials([usernamePassword(credentialsId: 'dockerhub-creds',
                        usernameVariable: 'DH_USER', passwordVariable: 'DH_TOKEN')]) {
                    sh '''
                        echo "$DH_TOKEN" | docker login -u "$DH_USER" --password-stdin
                        for c in backend pipeline frontend; do
                          docker push $IMAGE_PREFIX-$c:$IMAGE_TAG
                          docker push $IMAGE_PREFIX-$c:latest
                        done
                    '''
                }
            }
            post { always { sh 'docker logout || true' } }
        }

        stage('Déploiement Kubernetes') {
            steps {
                // On écrit le tag exact de l'image dans les manifests (traçabilité commit -> pod)
                sh '''
                    sed -i -E "s#image: tito2025/urban-mobility-(backend|pipeline|frontend):latest#image: ${IMAGE_PREFIX}-\\1:${IMAGE_TAG}#" k8s/app/*.yaml
                    grep -h "image:" k8s/app/*.yaml
                '''
                sshagent(credentials: ['deploy-ssh']) {
                    sh '''
                        SSH="ssh -o StrictHostKeyChecking=accept-new $DEPLOY_USER@$DEPLOY_HOST"
                        # 1) envoyer les manifests (sans secrets) sur le serveur
                        $SSH "rm -rf ~/k8s && mkdir -p ~/k8s"
                        scp -o StrictHostKeyChecking=accept-new -r k8s/app k8s/cassandra $DEPLOY_USER@$DEPLOY_HOST:~/k8s/
                        # 2) appliquer : Kubernetes fait un rolling update vers la nouvelle version
                        $SSH "kubectl apply -f ~/k8s/app/namespace.yaml \
                           && kubectl apply -f ~/k8s/cassandra/ \
                           && kubectl apply -f ~/k8s/app/ \
                           && kubectl -n $NAMESPACE annotate deployment/backend deployment/pipeline deployment/frontend \
                                kubernetes.io/change-cause='Jenkins build $IMAGE_TAG' --overwrite"
                    '''
                }
            }
        }

        stage('Vérification') {
            steps {
                sshagent(credentials: ['deploy-ssh']) {
                    sh '''
                        SSH="ssh -o StrictHostKeyChecking=accept-new $DEPLOY_USER@$DEPLOY_HOST"
                        for d in backend pipeline frontend; do
                          $SSH "kubectl -n $NAMESPACE rollout status deployment/$d --timeout=300s"
                        done
                        $SSH "kubectl -n $NAMESPACE get pods,svc,pvc,ingress -o wide"
                        # test fonctionnel : l'API répond via l'Ingress
                        $SSH "curl -fsS http://localhost/api/health"
                    '''
                }
            }
        }
    }

    post {
        success { echo "✅ Version ${env.IMAGE_TAG} testée, analysée, publiée et déployée." }
        failure { echo "❌ Échec : consulter l'étape en rouge ci-dessus." }
        always  { cleanWs(deleteDirs: true, notFailBuild: true) }
    }
}
