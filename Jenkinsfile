// Intégration continue : tests, qualité, construction et publication des images.
// Le déploiement Kubernetes sera ajouté après la mise en place du cluster.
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
    }
}
