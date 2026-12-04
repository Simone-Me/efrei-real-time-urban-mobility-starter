# Tests et qualité

## Lancer les tests

```bash
pytest --cov --cov-report=term-missing --cov-report=xml
```

Les tests ne touchent **ni le réseau ni de vraie base** : les clients HTTP, `psycopg` et le driver Cassandra sont remplacés par des faux objets (`monkeypatch`, `unittest.mock`).

| Fichier | Ce qui est testé |
|---|---|
| `test_dott_api.py`, `test_weather_api.py` | Clients des sources (tests du starter) |
| `test_transform.py` | Batterie, autonomie, valeurs nulles, doublons, coordonnées hors zone, dates futures, `is_available`, `battery_level`, `compute_fleet_stats`, `weather_to_record` |
| `test_config.py` | Lecture et validation des variables d'environnement |
| `test_loaders.py` | SQL généré, conversion des types, appels aux drivers PostgreSQL et Cassandra |
| `test_run.py` | Cycle complet avec de faux clients, panne Dott, panne météo, panne Cassandra, nouvelles tentatives de connexion |
| `test_api.py` | Chaque endpoint et chaque filtre, erreurs 422 / 404 / 503, `/health` en 200 et 503, `/metrics` |
| `test_db.py` | Construction des requêtes (paramétrées, sans injection SQL), tables absentes, session Cassandra |
| `test_frontend_logic.py` | Couleurs de batterie, paramètres d'URL, appels API et gestion des erreurs, fiche véhicule |
| `test_check_sources.py` | Script de vérification des sources |

## Couverture

- Périmètre (`.coveragerc` et `sonar-project.properties`) : `data_pipeline/`, `backend/`, `frontend/`.
- **Exclusions** :
  - `frontend/app.py` : uniquement de la mise en page Streamlit (widgets, graphiques, carte). Ce code ne se teste pas utilement en tests unitaires. Toute la logique (couleurs, filtres, appels API, gestion d'erreurs, fiche véhicule) est extraite dans `frontend/logic.py`, qui est couvert à 100 %.
  - `**/__init__.py` : fichiers vides.
- Seuil exigé : **≥ 80 %**. Le seuil est contrôlé par le Quality Gate SonarQube, sur la couverture globale (*Overall Code*).

## SonarQube — Quality Gate `Mobility-Gate`

| Condition (Overall Code) | Seuil d'échec |
|---|---|
| Coverage | < 80 % |
| Duplicated Lines (%) | > 3 % |
| Reliability Rating | pire que A |
| Security Rating | pire que A |

Dans Jenkins, l'étape *Quality Gate* attend la réponse de SonarQube (webhook) avec `waitForQualityGate abortPipeline: true`. En cas d'échec, le pipeline s'arrête : aucune image n'est construite ni publiée, et rien n'est déployé.
