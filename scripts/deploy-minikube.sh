#!/usr/bin/env bash
# Déploie (ou met à jour) la plateforme sur Minikube.
#
#   ./scripts/deploy-minikube.sh --local    # construit les images dans Minikube (sans Docker Hub)
#   ./scripts/deploy-minikube.sh <sha>      # images Docker Hub publiées par Jenkins (tag = SHA court)
#   ./scripts/deploy-minikube.sh            # images Docker Hub, tag "latest"
#
# Prérequis : minikube -p mobility start --cpus 4 --memory 8192 ; fichier .env
# contenant POSTGRES_PASSWORD (jamais commité) ; pour Docker Hub, le compte doit
# être renseigné dans k8s/kustomization.yaml (ou exporté : DOCKERHUB_USER=...).
set -euo pipefail
cd "$(dirname "$0")/.."

PROFILE="${MINIKUBE_PROFILE:-mobility}"
NS=mobility
TAG="${1:-latest}"

kubectl config use-context "$PROFILE" >/dev/null

if [ "$TAG" = "--local" ]; then
  TAG=local
  for c in api:backend dashboard:frontend etl:data_pipeline; do
    name=${c%%:*}; dir=${c##*:}
    echo "--- Build mobility-$name:local dans Minikube"
    minikube -p "$PROFILE" image build -t "mobility-$name:local" -f "$dir/Dockerfile" .
  done
  # Images locales : on retire le compte Docker Hub du nom de l'image.
  IMAGE_SED='s#[^ "]*/mobility-(api|dashboard|etl):latest#mobility-\1:local#'
else
  if grep -q "<DOCKERHUB_USER>" k8s/kustomization.yaml && [ -z "${DOCKERHUB_USER:-}" ]; then
    echo "Compte Docker Hub manquant : remplace <DOCKERHUB_USER> dans k8s/kustomization.yaml" >&2
    echo "ou lance : DOCKERHUB_USER=<ton_compte> $0 $TAG" >&2
    exit 1
  fi
  IMAGE_SED="s#(mobility-(api|dashboard|etl)):latest#\1:${TAG}#; s#<DOCKERHUB_USER>#${DOCKERHUB_USER:-<DOCKERHUB_USER>}#"
fi

kubectl apply -f k8s/namespace.yaml

# Secret créé à partir du .env local : la valeur ne passe jamais par Git.
if ! kubectl -n "$NS" get secret mobility-secrets >/dev/null 2>&1; then
  PG_PASSWORD="$(grep -E '^POSTGRES_PASSWORD=' .env | cut -d= -f2- | tr -d '\r')"
  [ -n "$PG_PASSWORD" ] || { echo "POSTGRES_PASSWORD manquant dans .env" >&2; exit 1; }
  kubectl -n "$NS" create secret generic mobility-secrets --from-literal=POSTGRES_PASSWORD="$PG_PASSWORD"
fi

# Rendu kustomize, puis remplacement du nom/tag des images.
kubectl kustomize k8s/ | sed -E "$IMAGE_SED" | kubectl apply -f -

for d in api dashboard; do
  kubectl -n "$NS" annotate "deployment/$d" kubernetes.io/change-cause="image ${TAG}" --overwrite >/dev/null
done

echo "--- Attente des workloads (Cassandra : plusieurs minutes)"
kubectl -n "$NS" rollout status statefulset/postgres  --timeout=300s
kubectl -n "$NS" rollout status statefulset/cassandra --timeout=1200s
kubectl -n "$NS" rollout status deployment/api        --timeout=300s
kubectl -n "$NS" rollout status deployment/dashboard  --timeout=300s

echo "--- État"
kubectl -n "$NS" get pods,svc,pvc,endpoints
kubectl -n "$NS" exec cassandra-0 -- nodetool status | grep -E "^(UN|DN|UJ)" || true

cat <<MSG

Déployé avec le tag ${TAG}. Pour accéder aux services (un terminal chacun) :
  kubectl -n mobility port-forward svc/dashboard 8501:8501   -> http://localhost:8501
  kubectl -n mobility port-forward svc/api 8000:8000         -> http://localhost:8000/docs
Première ingestion sans attendre le CronJob :
  kubectl -n mobility create job etl-\$(date +%s) --from=cronjob/etl
MSG
