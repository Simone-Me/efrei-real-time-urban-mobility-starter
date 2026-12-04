# Pipeline ETL

Point d'entrée : `python -m data_pipeline.run`. Il exécute **un** cycle puis s'arrête : code de sortie 0 si succès, 1 si échec, 2 si la configuration est invalide. La planification est externe : CronJob Kubernetes toutes les 10 minutes (`k8s/etl-cronjob.yaml`), ou `docker compose run --rm etl` en local.

## Étapes d'un cycle (`data_pipeline/run.py`)

1. Connexion à PostgreSQL, avec nouvelles tentatives car les bases peuvent démarrer après l'ETL. Création des tables si besoin (`database/postgres_init.sql`). Ouverture d'une ligne `ingestion_runs` (status `running`).
2. **Extraction** :
   - Dott GBFS `free_bike_status` (`sources/dott_api.py`) : en cas d'échec (`GBFSError`), le cycle est en **échec**.
   - Open-Meteo (`sources/weather_api.py`) : la météo est un enrichissement. En cas d'échec, le cycle **continue sans météo** et un avertissement est journalisé.
3. **Transformation** (`transform.py`, fonctions pures).
4. **PostgreSQL** : upsert des véhicules, suppression des véhicules absents du flux, upsert de la météo.
5. **Cassandra** : création du keyspace (RF lu dans `CASSANDRA_RF`) et des tables, insertion d'un snapshot par véhicule et d'une ligne d'agrégats.
6. Mise à jour de `ingestion_runs` : `success` avec le nombre de véhicules, ou `failed` avec le message d'erreur.

## Règles de transformation

| Règle | Détail |
|---|---|
| Renommage | `bike_id → vehicle_id`, `vehicle_type_id → vehicle_type` |
| Batterie | `current_fuel_percent` (0–1) × 100, bornée à 0–100, NaN si absente ou non numérique |
| Autonomie | `current_range_meters / 1000 → range_km` |
| Booléens | `is_disabled`, `is_reserved` → bool. Absent = `False`. Accepte aussi `0/1` et `"true"/"false"` |
| Dates | `last_reported` (epoch en s) → datetime UTC. Une date dans le futur est jugée aberrante : elle est remplacée par une valeur manquante et le véhicule est conservé |
| Filtrage | Suppression des lignes sans `vehicle_id` ou hors de Paris et de la petite couronne (lat 48.6–49.1, lon 2.0–2.7) |
| Doublons | Un seul enregistrement par `vehicle_id` : le `last_reported` le plus récent |
| Niveau batterie | `critical` < 20 %, `low` 20 à < 40 %, `ok` ≥ 40 %, `unknown` si absente |

### Règle de disponibilité

`is_available = not is_disabled and not is_reserved`

C'est une **estimation** calculée à partir des indicateurs publiés dans le flux GBFS, **pas une garantie de disponibilité commerciale**. Un véhicule « disponible » peut ne pas être louable : état physique, zone de restriction, règles internes Dott non publiées.

## Rôle de chaque base

| | PostgreSQL | Cassandra |
|---|---|---|
| Contenu | État **courant** : `vehicles_current` (1 ligne par véhicule), `weather_current` (1 ligne), `ingestion_runs` (journal des cycles) | **Historique** : `vehicle_snapshots` (1 ligne par véhicule et par cycle, TTL 7 jours), `fleet_stats` (1 ligne d'agrégats par cycle) |
| Pourquoi | Filtres combinés et agrégats SQL pour les KPI, upsert transactionnel | Volume d'écriture élevé, accès par partition temporelle, réplication RF=3 |
| Stratégie | Upsert `ON CONFLICT (vehicle_id)`, puis `DELETE` des lignes dont `ingested_at` est antérieur au cycle. Un flux vide ne vide pas la table : c'est plus probablement un incident côté source | Insertion seule (append). Expiration automatique des snapshots par TTL |

### Modèle Cassandra

- `vehicle_snapshots` : clé de partition `vehicle_id`, clustering `snapshot_ts DESC`. On obtient l'historique d'un véhicule en lisant une seule partition, les plus récents en premier.
- `fleet_stats` : clé de partition `day` (date), clustering `snapshot_ts DESC`. Les courbes d'une période se lisent en une requête par jour. Une partition contient au plus 144 lignes par jour (un cycle toutes les 10 min).

Cohérence des écritures : `LOCAL_QUORUM` par défaut (`CASSANDRA_CONSISTENCY`). Avec RF=3, l'écriture est validée par 2 réplicas sur 3. Voir [cassandra-tests.md](cassandra-tests.md).
