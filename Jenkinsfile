// Chaîne CI/CD : tests, qualité, images, publication, puis déploiement avec
// Docker Compose à partir des images publiées sur Docker Hub.
// Les bases de données doivent déjà être démarrées : elles ne sont pas recréées.
pipeline {
    agent any

    triggers {
        // Jenkins tourne en local : il interroge GitHub au lieu de recevoir un webhook.
        pollSCM('H/2 * * * *')
    }

    options {
        timestamps()
        disableConcurrentBuilds()
        timeout(time: 30, unit: 'MINUTES')
        buildDiscarder(logRotator(numToKeepStr: '20'))
    }

    environment {
        SONAR_NETWORK = 'urban-mobility_default'
    }

    stages {
        stage('Checkout') {
            steps {
                checkout scm
                script {
                    // Chaque image est reliée au commit qui l'a produite.
                    env.IMAGE_TAG = sh(script: 'git rev-parse --short=7 HEAD', returnStdout: true).trim()
                }
            }
        }

        stage('Préparation') {
            steps {
                sh 'uv venv --clear --python 3.11 .venv'
                sh 'uv pip install --python .venv -r requirements.txt'
            }
        }

        stage('Tests') {
            steps {
                sh '.venv/bin/python -m pytest --cov --cov-report=xml --cov-report=term --junitxml=reports/junit.xml'
            }
            post {
                always {
                    junit 'reports/junit.xml'
                    archiveArtifacts artifacts: 'coverage.xml', allowEmptyArchive: true
                }
            }
        }

        stage('Analyse qualité') {
            steps {
                withCredentials([string(credentialsId: 'sonar-token', variable: 'SONAR_TOKEN')]) {
                    // Échoue si le Quality Gate échoue : la suite du pipeline est bloquée.
                    sh '''
                        docker run --rm --volumes-from "$(hostname)" --network "$SONAR_NETWORK" \
                            -e SONAR_TOKEN -e SONAR_HOST_URL=http://sonarqube:9000 \
                            -w "$WORKSPACE" sonarsource/sonar-scanner-cli:latest \
                            -Dsonar.projectBaseDir="$WORKSPACE" -Dsonar.qualitygate.wait=true
                    '''
                }
            }
        }

        stage('Build Docker') {
            steps {
                withCredentials([usernamePassword(credentialsId: 'dockerhub', usernameVariable: 'DOCKER_USER', passwordVariable: 'DOCKER_PASSWORD')]) {
                    sh '''
                        for component in api:backend dashboard:frontend pipeline:data_pipeline; do
                            image="$DOCKER_USER/urban-mobility-${component%:*}"
                            docker build -f "${component#*:}/Dockerfile" \
                                --label org.opencontainers.image.revision="$(git rev-parse HEAD)" \
                                -t "$image:$IMAGE_TAG" -t "$image:latest" .
                        done
                    '''
                }
            }
        }

        stage('Publication') {
            steps {
                withCredentials([usernamePassword(credentialsId: 'dockerhub', usernameVariable: 'DOCKER_USER', passwordVariable: 'DOCKER_PASSWORD')]) {
                    sh '''
                        # Connexion dans un dossier temporaire, supprimé à la fin.
                        export DOCKER_CONFIG="$(mktemp -d)"
                        trap 'rm -rf "$DOCKER_CONFIG"' EXIT
                        echo "$DOCKER_PASSWORD" | docker login -u "$DOCKER_USER" --password-stdin
                        for name in api dashboard pipeline; do
                            image="$DOCKER_USER/urban-mobility-$name"
                            docker push "$image:$IMAGE_TAG"
                            docker push "$image:latest"
                        done
                    '''
                }
            }
        }

        stage('Déploiement') {
            steps {
                withCredentials([string(credentialsId: 'postgres-password', variable: 'POSTGRES_PASSWORD')]) {
                    sh '''
                        if ! docker compose ps --status running --services | grep -qx postgres; then
                            echo "Bases arrêtées : lancer d'abord docker compose up -d sur l'hôte." >&2
                            exit 1
                        fi
                        # IMAGE_TAG désigne le commit : on déploie exactement les images publiées.
                        docker compose pull api dashboard pipeline
                        docker compose up -d --no-deps --no-build --wait --wait-timeout 180 api dashboard pipeline
                    '''
                }
            }
        }

        stage('Vérification') {
            steps {
                sh '''
                    curl -fsS http://api:8000/api/health | tee health.json
                    grep -q '"status":"ok"' health.json
                    curl -fsS http://dashboard:8501/_stcore/health
                    echo
                    for service in api dashboard pipeline; do
                        running=$(docker ps --filter label=com.docker.compose.project=urban-mobility --filter label=com.docker.compose.service="$service" --format '{{.Image}}')
                        echo "$service : $running"
                        case "$running" in
                            *":$IMAGE_TAG") ;;
                            *) echo "$service n'exécute pas la version $IMAGE_TAG" >&2; exit 1 ;;
                        esac
                    done
                '''
            }
        }
    }
}
