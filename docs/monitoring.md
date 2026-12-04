# Monitoring (Prometheus + Grafana)

## Installation

```bash
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo update
kubectl create namespace monitoring   # + Secret grafana-admin (voir deploiement.md)
helm upgrade --install monitoring prometheus-community/kube-prometheus-stack \
  -n monitoring -f monitoring/values.yaml
kubectl apply -k monitoring/      # ServiceMonitor de l'API et tableau de bord Grafana

kubectl -n monitoring port-forward svc/monitoring-grafana 3000:80              # http://localhost:3000
kubectl -n monitoring port-forward svc/monitoring-kube-prometheus-prometheus 9090:9090   # http://localhost:9090
```

- `monitoring/values.yaml` : Alertmanager désactivé, rétention 5 jours, Grafana accessible par `port-forward`. Le mot de passe administrateur vient du Secret `grafana-admin`.
- `monitoring/servicemonitor-api.yaml` : Prometheus lit `/metrics` sur le Service `api` toutes les 30 s.
- `monitoring/grafana-dashboard.json` : tableau de bord **« Mobility – Supervision »**. Il est chargé automatiquement par le sidecar Grafana, via une ConfigMap portant le label `grafana_dashboard=1`.

## Panneaux

| Panneau | Requête PromQL | Ce qu'il détecte |
|---|---|---|
| Pods non prêts | `sum(kube_pod_status_ready{namespace="mobility",condition="false"})` | Un pod indisponible |
| Réplicas Cassandra prêts | `kube_statefulset_status_replicas_ready{namespace="mobility",statefulset="cassandra"}` | Un nœud Cassandra perdu (passe de 3 à 2) |
| API joignable | `sum(up{namespace="mobility",service="api"})` | Prometheus n'arrive plus à lire l'API |
| Cassandra vue par l'API | `min(mobility_cassandra_up)` | Cassandra injoignable depuis l'application |
| Âge dernière ingestion | `time() - max(mobility_last_ingestion_timestamp)` | Pipeline bloqué (> 15 min : orange, > 30 min : rouge) |
| Requêtes API/s | `sum(rate(http_requests_total{namespace="mobility"}[5m])) by (handler)` | Trafic |
| Taux d'erreurs 5xx | ratio des `http_requests_total{status="5xx"}` | Erreurs serveur |
| Latence p95 | `histogram_quantile(0.95, ...http_request_duration_seconds_bucket...)` | Dégradation des temps de réponse |
| Mémoire / CPU par pod | `container_memory_working_set_bytes`, `container_cpu_usage_seconds_total` | Saturation des ressources |
| Redémarrages | `kube_pod_container_status_restarts_total` | Pods qui crashent en boucle |

Les tableaux de bord fournis par le chart (*Kubernetes / Compute Resources / Namespace (Pods)*) complètent cette vue. Filtrer sur le namespace `mobility`.

## Dashboard métier ou supervision technique

| | Dashboard Streamlit (métier) | Grafana (supervision technique) |
|---|---|---|
| Public | Opérateurs de la flotte | Équipe d'exploitation (DevOps) |
| Question | « Où sont les vélos, combien sont à recharger ? » | « La plateforme fonctionne-t-elle ? » |
| Données | Véhicules, batteries, météo (via l'API) | Métriques des pods, de l'API, de Cassandra et du pipeline (Prometheus) |
| Exemple | Carte des véhicules < 20 % de batterie | Panneau « Réplicas Cassandra prêts » à 2 pendant une panne |
