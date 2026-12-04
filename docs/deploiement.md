# Déploiement (Jenkins local → Docker Hub → Minikube)

Choix validé par le formateur : tout tourne **en local**, sans service cloud payant. La **chaîne CI** (tests, SonarQube, build, publication Docker Hub) tourne dans Jenkins (`ci/docker-compose.yml`). Le **cluster Kubernetes** tourne sur Minikube et récupère les images publiées sur Docker Hub : l'image déployée est exactement celle que Jenkins a testée et publiée.

```
git push ──▶ GitHub ◀── Jenkins (local, pollSCM) ──▶ Docker Hub ──pull──▶ Minikube : ./scripts/deploy-minikube.sh <sha>
```

## Infrastructure

| Machine | Rôle |
|---|---|
| PC de développement (Docker Desktop, WSL2) | Jenkins + SonarQube (`ci/docker-compose.yml`, ports 8080 et 9000) ; Minikube (driver Docker), `kubectl`, `helm` |

Démarrer le cluster (Cassandra x3 + Prometheus demandent de la mémoire) :

```bash
minikube -p mobility start --cpus 4 --memory 8192 --disk-size 30g   # profil dédié, contexte kubectl "mobility"
kubectl get nodes
```

Sous Windows (WSL 2), Docker Desktop n'a par défaut que la moitié de la RAM. Créer `%UserProfile%\.wslconfig` avec `[wsl2]` / `memory=11GB`, puis `wsl --shutdown` et relancer Docker Desktop. Arrêter la stack `docker compose` avant, pour libérer la mémoire.

## Manifests (`k8s/`, rendus avec kustomize)

| Fichier | Ressources |
|---|---|
| `namespace.yaml` | Namespace `mobility` |
| `configmap.yaml` | Configuration non sensible (hôtes, RF=3, cohérence, URL de l'API) |
| `postgres.yaml` | Service et StatefulSet (1 réplica, PVC 2 Gi), probes `pg_isready` |
| `cassandra.yaml` | Service **headless** et StatefulSet de **3 réplicas** (PVC 2 Gi chacun), probes TCP, `nodetool drain` à l'arrêt |
| `api.yaml` | Service et Deployment (2 réplicas, RollingUpdate `maxUnavailable: 0`), readiness `/health`, liveness `/health/live` |
| `dashboard.yaml` | Service et Deployment (1 réplica), probes `/_stcore/health` |
| `etl-cronjob.yaml` | CronJob toutes les 10 min, `concurrencyPolicy: Forbid` |
| `kustomization.yaml` | Liste des ressources et images Docker Hub (`simone21/mobility-*`) |

Chaque conteneur a des `requests` et `limits` CPU/mémoire. La politique de redémarrage est `Always` pour les Deployments et `OnFailure` pour le CronJob. Les PVC utilisent la StorageClass par défaut de Minikube (`standard`).

## Secrets (créés sur le cluster, jamais dans Git)

`scripts/deploy-minikube.sh` crée `mobility-secrets` à partir du `POSTGRES_PASSWORD` du fichier `.env` local (non commité). Pour Grafana :

```bash
kubectl create namespace monitoring
kubectl -n monitoring create secret generic grafana-admin \
  --from-literal=admin-user=admin --from-literal=admin-password='<mot-de-passe>'
```

## Déploiement

Une fois que Jenkins a publié les images (le tag est le SHA court affiché à la fin du build) :

```bash
./scripts/deploy-minikube.sh <sha>        # ou sans argument : tag latest
./scripts/deploy-minikube.sh --local      # sans Docker Hub : images construites dans Minikube (test)
```

Le script :
1. applique le namespace et crée le Secret s'il n'existe pas ;
2. rend `k8s/` avec kustomize, remplace le tag des 3 images par `<sha>`, puis `kubectl apply` ;
3. annote les Deployments avec `kubernetes.io/change-cause="image <sha>"` ;
4. attend `rollout status` sur Postgres, Cassandra, l'API et le dashboard ;
5. affiche `kubectl get pods,svc,pvc,endpoints` et `nodetool status`.

Accès (un terminal par commande) :

```bash
kubectl -n mobility port-forward svc/dashboard 8501:8501    # http://localhost:8501
kubectl -n mobility port-forward svc/api 8000:8000          # http://localhost:8000/docs
kubectl -n mobility create job etl-manual --from=cronjob/etl   # ingestion immédiate
kubectl -n mobility logs job/etl-manual -f
```

## Mise à jour et retour arrière

Mise à jour : nouveau commit → Jenkins publie `<nouveau_sha>` → `./scripts/deploy-minikube.sh <nouveau_sha>`. Comme `maxUnavailable: 0`, une version dont la readinessProbe échoue ne remplace jamais les pods existants.

Retour arrière :

```bash
kubectl -n mobility rollout history deployment/api            # la colonne CHANGE-CAUSE montre le tag
kubectl -n mobility rollout undo deployment/api               # version précédente
kubectl -n mobility rollout undo deployment/api --to-revision=3
# ou redéployer entièrement un tag connu (API, dashboard et ETL ensemble) :
./scripts/deploy-minikube.sh <ancien_sha>
```

## Arrêt

```bash
minikube stop          # conserve les volumes
minikube delete        # supprime tout le cluster
```
