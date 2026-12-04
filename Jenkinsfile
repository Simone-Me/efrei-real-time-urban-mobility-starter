// CI locale (Jenkins + SonarQube : ci/docker-compose.yml) : tests, qualité, build et
// publication des images sur Docker Hub. Le déploiement Kubernetes se fait sur Minikube
// avec ./scripts/deploy-minikube.sh <tag>.
pipeline {
  agent any
  options { timestamps(); disableConcurrentBuilds(); buildDiscarder(logRotator(numToKeepStr: '20')) }

  // Jenkins tourne en local : GitHub ne peut pas appeler un webhook, Jenkins interroge donc
  // le dépôt toutes les 2 minutes et lance un build s'il y a un nouveau commit.
  triggers { pollSCM('H/2 * * * *') }

  environment {
    DOCKERHUB_USER = 'simone21'
  }

  stages {
    stage('Checkout') {
      steps {
        checkout scm
        script { env.IMAGE_TAG = sh(script: 'git rev-parse --short HEAD', returnStdout: true).trim() }
        echo "Version : ${env.IMAGE_TAG}"
      }
    }

    stage('Préparation') {
      steps {
        sh '''
          python3 -m venv .venv
          . .venv/bin/activate
          pip install --upgrade pip
          pip install -r requirements-dev.txt
        '''
      }
    }

    stage('Tests') {
      steps {
        sh '''
          . .venv/bin/activate
          mkdir -p reports
          pytest --cov --cov-report=xml:coverage.xml --cov-report=term --junitxml=reports/junit.xml
        '''
      }
      post { always { junit 'reports/junit.xml' } }
    }

    stage('Analyse SonarQube') {
      steps {
        withSonarQubeEnv('sonarqube') {
          sh "${tool 'SonarScanner'}/bin/sonar-scanner -Dsonar.projectVersion=${env.IMAGE_TAG}"
        }
      }
    }

    stage('Quality Gate') {
      steps {
        timeout(time: 10, unit: 'MINUTES') {
          waitForQualityGate abortPipeline: true
        }
      }
    }

    stage('Build Docker') {
      steps {
        sh '''
          for c in api:backend dashboard:frontend etl:data_pipeline; do
            name=${c%%:*}; dir=${c##*:}
            docker build \
              --label org.opencontainers.image.revision=$IMAGE_TAG \
              -t $DOCKERHUB_USER/mobility-$name:$IMAGE_TAG \
              -t $DOCKERHUB_USER/mobility-$name:latest \
              -f $dir/Dockerfile .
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
            for name in api dashboard etl; do
              docker push $DOCKERHUB_USER/mobility-$name:$IMAGE_TAG
              docker push $DOCKERHUB_USER/mobility-$name:latest
            done
          '''
        }
      }
    }

    stage('Vérification images') {
      steps {
        // Les images publiées existent bien sur Docker Hub avec le tag du commit.
        sh '''
          for name in api dashboard etl; do
            docker manifest inspect $DOCKERHUB_USER/mobility-$name:$IMAGE_TAG > /dev/null
            echo "OK $DOCKERHUB_USER/mobility-$name:$IMAGE_TAG"
          done
        '''
      }
    }
  }

  post {
    always { sh 'docker logout || true' }
    success { echo "Images ${env.IMAGE_TAG} publiées. Déploiement local : ./scripts/deploy-minikube.sh ${env.IMAGE_TAG}" }
  }
}
