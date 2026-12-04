# Installation et lancement local

## Prérequis

- Python 3.11 (le driver Cassandra est plus fiable en 3.11, et c'est la version des images)
- Docker Desktop (ou Docker Engine + plugin compose)
- Git. Sous Windows, utiliser **Git Bash** dans le terminal intégré de VS Code.

## Variables d'environnement

Copier `.env.example` en `.env`, puis remplacer les valeurs factices. Le fichier `.env` est ignoré par Git.

| Variable | Utilisée par | Rôle | Défaut |
|---|---|---|---|
| `POSTGRES_HOST` / `POSTGRES_PORT` | ETL, API | Serveur PostgreSQL | `postgres` / `5432` |
| `POSTGRES_DB` / `POSTGRES_USER` | ETL, API, Postgres | Base et utilisateur | `mobility` |
| `POSTGRES_PASSWORD` | ETL, API, Postgres | **Secret.** Obligatoire | — |
| `CASSANDRA_HOSTS` | ETL, API | Points de contact (séparés par des virgules) | `cassandra-1,cassandra-2,cassandra-3` |
| `CASSANDRA_KEYSPACE` | ETL, API | Keyspace | `mobility` |
| `CASSANDRA_DC` | ETL, API | Datacenter local | `datacenter1` |
| `CASSANDRA_RF` | ETL | Facteur de réplication à la création du keyspace | `3` (cluster de 3 nœuds) |
| `CASSANDRA_CONSISTENCY` | ETL | Niveau de cohérence des écritures | `LOCAL_QUORUM` |
| `WEATHER_LATITUDE` / `WEATHER_LONGITUDE` | ETL | Point météo | Paris |
| `DB_CONNECT_ATTEMPTS` / `DB_CONNECT_DELAY_S` | ETL | Nouvelles tentatives de connexion | `10` / `10` |
| `API_URL` | Dashboard | URL de l'API | `http://localhost:8000` |
| `LOG_LEVEL` | tous | Niveau de logs | `INFO` |

## Lancer la stack

```bash
cp .env.example .env                       # puis changer POSTGRES_PASSWORD
docker compose up -d --build postgres cassandra-1 cassandra-2 cassandra-3 api dashboard
docker compose ps                          # attendre "healthy" (3 nœuds Cassandra démarrés l'un après l'autre : ~3-4 min)
docker compose run --rm --build etl        # un cycle d'ingestion
curl localhost:8000/health
```

- Dashboard : http://localhost:8501
- Swagger : http://localhost:8000/docs

Arrêt : `docker compose down`. Ajouter `-v` pour effacer aussi les données. **Si tu changes `POSTGRES_PASSWORD` après le premier lancement**, fais `docker compose down -v`, car le mot de passe est fixé à la création du volume.

## Développement sans Docker

```bash
py -3.11 -m venv .venv
source .venv/Scripts/activate              # Linux/macOS : source .venv/bin/activate
pip install -r requirements-dev.txt
pytest --cov --cov-report=term-missing
python -m data_pipeline.check_sources      # teste l'accès aux API publiques
```
