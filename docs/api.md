# API FastAPI

Documentation interactive : `/docs` (Swagger) et `/redoc`.
- Local : http://localhost:8000/docs
- Minikube : `kubectl -n mobility port-forward svc/api 8000:8000`, puis http://localhost:8000/docs

| Endpoint | Rôle | Codes |
|---|---|---|
| `GET /health` (alias `/api/health`) | Readiness : vérifie PostgreSQL et Cassandra | 200 / 503 |
| `GET /health/live` | Liveness : le process répond | 200 |
| `GET /vehicles` | Véhicules courants (carte, distributions) | 200 / 422 / 503 |
| `GET /kpis` | Les 7 KPI, avec les mêmes filtres que `/vehicles` | 200 / 422 / 503 |
| `GET /stats/status` | Répartition disponible / désactivé / réservé | 200 / 503 |
| `GET /history/fleet?start=YYYY-MM-DD&end=YYYY-MM-DD` | Séries temporelles depuis Cassandra (31 jours max) | 200 / 422 / 503 |
| `GET /weather/current` | Dernière météo ingérée | 200 / 404 / 503 |
| `GET /ingestion/last` | Dernière ingestion réussie | 200 / 404 / 503 |
| `GET /metrics` | Métriques Prometheus | 200 |

## Filtres de `/vehicles` et `/kpis`

| Paramètre | Type | Effet |
|---|---|---|
| `min_battery`, `max_battery` | 0–100 | `battery_pct` entre les bornes (incluses) |
| `min_range_km` | ≥ 0 | Autonomie minimale |
| `available` | `true` / `false` | Disponibilité estimée |
| `vehicle_type` | texte | Type exact |
| `battery_level` | `critical` / `low` / `ok` | Niveau de batterie (`critical` = < 20 %) |
| `limit` (`/vehicles` uniquement) | 1–20000 | Nombre maximal de lignes (défaut 5000) |

Exemple, tous les véhicules dont la batterie est inférieure à 20 % : `GET /vehicles?battery_level=critical`.

Une valeur invalide renvoie **422**, avec le détail de l'erreur. Une base injoignable renvoie **503**.

## KPI renvoyés par `/kpis`

`total`, `available`, `avg_battery_pct`, `critical` (batterie < 20 %), `disabled`, `reserved`, `avg_range_km`.

## Métriques Prometheus spécifiques

| Métrique | Signification |
|---|---|
| `mobility_postgres_up` | 1 si l'API joint PostgreSQL |
| `mobility_cassandra_up` | 1 si l'API joint Cassandra |
| `mobility_last_ingestion_timestamp` | Horodatage Unix de la dernière ingestion réussie |
| `http_requests_total`, `http_request_duration_seconds` | Fournies par `prometheus-fastapi-instrumentator` |

Les gauges sont mises à jour à chaque appel de `/health`. La readinessProbe Kubernetes l'appelle toutes les 10 s.
