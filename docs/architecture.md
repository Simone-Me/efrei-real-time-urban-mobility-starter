# Architecture

## Vue d'ensemble

```
                         PC de développement (Docker Desktop, WSL2)
 ┌──────────────┐ push ┌──────────┐ pollSCM 2 min ┌───────────────────────────────────────┐
 │ code (VS Code)│────▶│  GitHub  │◀──────────────│ Jenkins  :8080   (ci/docker-compose)   │
 └──────────────┘      │ (fork,   │               │  tests → analyse ─▶ SonarQube :9000    │
                       │  dev)    │               │          ◀─ webhook Quality Gate       │
                       └──────────┘               │  build 3 images (Docker de l'hôte)     │
                                                  └───────────────┬───────────────────────┘
                                                      docker push │ tags <sha> + latest
                                                  ┌───────────────▼───────┐
                                                  │ Docker Hub (simone21) │
                                                  └───────────────┬───────┘
                                  docker pull (scripts/deploy-minikube.sh <sha>)
                                  ┌───────────────────────────────▼──────────────┐
                                  │ Minikube (profil "mobility")                 │
                                  │ ns mobility : cassandra-0/1/2 (StatefulSet), │
                                  │   postgres, api, dashboard, etl (CronJob)    │
                                  │ ns monitoring : Prometheus + Grafana         │
                                  └──────────────────────────────────────────────┘
```

Toute la chaîne tourne **en local**, sans service payant (choix validé par le formateur). Seuls GitHub et Docker Hub (gratuits) sont en ligne.

## Flux de données

```
Dott GBFS ─┐                      ┌─▶ PostgreSQL  (état courant : vehicles_current,
           ├─▶ ETL (CronJob 10 min)│                weather_current, ingestion_runs)
Open-Meteo ┘   extract → transform ┤
                                   └─▶ Cassandra   (historique : vehicle_snapshots, fleet_stats)
                                                        │
              Dashboard Streamlit ◀── API FastAPI ◀─────┘
```

- Le **dashboard ne lit jamais les bases** : il consomme uniquement l'API (`API_URL`).
- L'**API ne fait que lire**. Les schémas sont créés par l'ETL (scripts idempotents dans `database/`).
- La synchronisation PostgreSQL / Cassandra est **applicative** : chaque cycle ETL écrit dans les deux bases. Ce n'est pas une réplication native entre elles.

## Choix techniques

| Domaine | Choix | Raison |
|---|---|---|
| Dashboard | Streamlit + Plotly + Folium | Tout en Python, même langage que le reste du projet |
| API | FastAPI | Documentation OpenAPI automatique, validation Pydantic des paramètres |
| Données courantes | PostgreSQL 16 | Upsert transactionnel, agrégats SQL pour les KPI avec filtres |
| Historique | Cassandra 4.1 | Écritures massives à chaque cycle, requêtes par partition temporelle, réplication RF=3 |
| Orchestration | Minikube en local (validé par le formateur) | Kubernetes complet sur le poste, sans service cloud payant |
| Exposition | `kubectl port-forward` | Pas d'Ingress nécessaire pour un cluster local |
| CI | Jenkins + SonarQube en docker compose, en local | Configuration reproductible ; Jenkins interroge GitHub (`pollSCM`) car un webhook ne peut pas joindre un poste local |
| Images | Docker Hub, tag = SHA court du commit | Traçabilité commit ↔ image ↔ déploiement |

## Limites connues

- Les 3 nœuds Cassandra sont 3 pods distincts, chacun avec son volume, mais sur **une seule machine** (le nœud Minikube). C'est un environnement de test. En production, on les répartirait sur 3 machines (`podAntiAffinity`).
- La disponibilité affichée est une **estimation** (voir [etl.md](etl.md)).
