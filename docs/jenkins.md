# Pipeline Jenkins

Fichier : [`Jenkinsfile`](../Jenkinsfile). Jenkins tourne en local : GitHub ne peut pas lui envoyer de webhook. Le Jenkinsfile déclare donc `triggers { pollSCM('H/2 * * * *') }` : toutes les 2 minutes, Jenkins regarde s'il y a un nouveau commit sur `dev` et lance un build si c'est le cas.

| Étape | Action |
|---|---|
| Checkout | Récupère le code. `IMAGE_TAG` = SHA court du commit |
| Préparation | venv Python et `pip install -r requirements-dev.txt` |
| Tests | `pytest` avec couverture (`coverage.xml`) et rapport JUnit (`reports/junit.xml`) |
| Analyse SonarQube | `sonar-scanner` avec `sonar.projectVersion = IMAGE_TAG` |
| Quality Gate | Attend le verdict. **Le pipeline s'arrête s'il échoue** |
| Build Docker | 3 images (`mobility-api`, `mobility-dashboard`, `mobility-etl`), tags `<sha>` et `latest`, label OCI `revision` |
| Publication Docker Hub | `docker push` des deux tags |
| Vérification images | `docker manifest inspect` : les 3 images existent sur Docker Hub avec le tag du commit |

Le déploiement Kubernetes se fait ensuite sur Minikube en local avec `./scripts/deploy-minikube.sh <sha>` (voir [deploiement.md](deploiement.md)). L'image déployée est celle que Jenkins a publiée, identifiée par le SHA du commit.

## Credentials Jenkins (noms uniquement, jamais les valeurs)

| ID | Type | Usage |
|---|---|---|
| `dockerhub-creds` | Username with password | Utilisateur Docker Hub et access token (Read & Write) |
| `sonar-token` | Secret text | Token SonarQube (serveur `sonarqube` configuré dans *Manage Jenkins → System*) |

Outil requis : *SonarQube Scanner installations* → nom `SonarScanner`.

## Serveur CI (local)

`ci/docker-compose.yml` lance Jenkins, SonarQube et sa base PostgreSQL, dans un projet Compose séparé de l'application (groupe `ci` dans Docker Desktop).

```bash
cp ci/.env.example ci/.env        # puis changer SONAR_DB_PASSWORD (ci/.env n'est jamais commité)
docker compose -f ci/docker-compose.yml up -d --build
docker exec jenkins cat /var/jenkins_home/secrets/initialAdminPassword
```

- **Jenkins** (`ci/jenkins/Dockerfile`) ajoute Python et `docker-cli` à l'image officielle. Il ne contient pas de démon Docker : il utilise celui de l'hôte via `/var/run/docker.sock`. `DOCKER_GID` vaut `0` sous Docker Desktop.
- **SonarQube** : `SONAR_ES_BOOTSTRAP_CHECKS_DISABLE=true`, car WSL2 a un `vm.max_map_count` trop bas pour Elasticsearch.
- Jenkins et SonarQube sont sur le même réseau Docker et s'appellent par leur nom de conteneur (`http://sonarqube:9000`, `http://jenkins:8080`).

## Configuration SonarQube ↔ Jenkins

| Où | Réglage |
|---|---|
| SonarQube → My Account → Security | Token *Global Analysis Token*, enregistré dans Jenkins sous l'ID `sonar-token` |
| SonarQube → Administration → Webhooks | `jenkins` → `http://jenkins:8080/sonarqube-webhook/` : prévient Jenkins à la fin de l'analyse (étape *Quality Gate*) |
| SonarQube → Administration → General settings → Security | Adresse privée de Jenkins autorisée pour les webhooks (sinon SonarQube refuse l'URL) |
| Jenkins → System → SonarQube servers | Nom `sonarqube`, URL `http://sonarqube:9000`, token `sonar-token` |
| Jenkins → Tools | *SonarQube Scanner installations* : `SonarScanner`, installation automatique |

## Images publiées

- https://hub.docker.com/r/simone21/mobility-api
- https://hub.docker.com/r/simone21/mobility-dashboard
- https://hub.docker.com/r/simone21/mobility-etl

Pour vérifier qu'une image tourne sur une autre machine que le serveur CI :

```bash
docker pull simone21/mobility-api:<sha>
docker run --rm -p 8000:8000 simone21/mobility-api:<sha>
curl localhost:8000/health/live
```
