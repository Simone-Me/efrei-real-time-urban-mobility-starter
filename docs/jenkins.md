# Pipeline Jenkins

Fichier : [`Jenkinsfile`](../Jenkinsfile). Il est déclenché par le webhook GitHub (`http://<IP_CI>:8080/github-webhook/`) à chaque push sur `dev`.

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

Le déploiement Kubernetes se fait ensuite sur Minikube en local avec `./scripts/deploy-minikube.sh <sha>` (voir [deploiement.md](deploiement.md)). Jenkins tourne sur AWS et ne peut pas joindre un cluster local : ce découpage a été validé par le formateur.

## Credentials Jenkins (noms uniquement, jamais les valeurs)

| ID | Type | Usage |
|---|---|---|
| `dockerhub-creds` | Username with password | Utilisateur Docker Hub et access token (Read & Write) |
| `sonar-token` | Secret text | Token SonarQube (serveur `sonarqube` configuré dans *Manage Jenkins → System*) |

Outil requis : *SonarQube Scanner installations* → nom `SonarScanner`.

## Serveur CI

`ci/docker-compose.yml` lance Jenkins (image `ci/jenkins/Dockerfile`, qui ajoute Python, et le client Docker), SonarQube et sa base PostgreSQL. Le fichier `ci/.env` (`DOCKER_GID`, `SONAR_DB_PASSWORD`) est généré sur le serveur et n'est jamais commité.

## Images publiées

- https://hub.docker.com/r/<DOCKERHUB_USER>/mobility-api
- https://hub.docker.com/r/<DOCKERHUB_USER>/mobility-dashboard
- https://hub.docker.com/r/<DOCKERHUB_USER>/mobility-etl

Pour vérifier qu'une image tourne sur une autre machine que le serveur CI :

```bash
docker pull <DOCKERHUB_USER>/mobility-api:<sha>
docker run --rm -p 8000:8000 <DOCKERHUB_USER>/mobility-api:<sha>
curl localhost:8000/health/live
```
