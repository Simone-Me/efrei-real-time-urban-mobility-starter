"""Chargement des données courantes dans PostgreSQL.

Stratégie : à chaque cycle, upsert de tous les véhicules du flux
(``INSERT ... ON CONFLICT DO UPDATE``) avec le même ``ingested_at``, puis
suppression des véhicules qui n'ont pas été mis à jour (absents du dernier flux).
"""
from __future__ import annotations

import logging
import math
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import psycopg

from data_pipeline.config import Settings

logger = logging.getLogger(__name__)

SCHEMA_FILE = Path(__file__).resolve().parents[1] / "database" / "postgres_init.sql"

VEHICLE_FIELDS = (
    "vehicle_id",
    "vehicle_type",
    "lat",
    "lon",
    "battery_pct",
    "range_km",
    "is_disabled",
    "is_reserved",
    "is_available",
    "battery_level",
    "last_reported",
)

UPSERT_VEHICLE_SQL = f"""
INSERT INTO vehicles_current ({", ".join(VEHICLE_FIELDS)}, ingested_at)
VALUES ({", ".join(["%s"] * len(VEHICLE_FIELDS))}, %s)
ON CONFLICT (vehicle_id) DO UPDATE SET
    {", ".join(f"{f} = EXCLUDED.{f}" for f in VEHICLE_FIELDS[1:])},
    ingested_at = EXCLUDED.ingested_at
"""

DELETE_STALE_SQL = "DELETE FROM vehicles_current WHERE ingested_at < %s"

UPSERT_WEATHER_SQL = """
INSERT INTO weather_current (id, observed_at, temperature_c, humidity_pct, precipitation_mm, wind_kmh)
VALUES (1, %s, %s, %s, %s, %s)
ON CONFLICT (id) DO UPDATE SET
    observed_at = EXCLUDED.observed_at,
    temperature_c = EXCLUDED.temperature_c,
    humidity_pct = EXCLUDED.humidity_pct,
    precipitation_mm = EXCLUDED.precipitation_mm,
    wind_kmh = EXCLUDED.wind_kmh
"""

START_RUN_SQL = "INSERT INTO ingestion_runs (started_at, status) VALUES (%s, 'running') RETURNING id"
FINISH_RUN_SQL = """
UPDATE ingestion_runs
SET finished_at = %s, status = %s, vehicle_count = %s, error = %s
WHERE id = %s
"""


def connect(settings: Settings) -> psycopg.Connection:
    """Ouvre une connexion PostgreSQL."""
    return psycopg.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        dbname=settings.postgres_db,
        user=settings.postgres_user,
        password=settings.postgres_password,
        connect_timeout=10,
    )


def ensure_schema(conn: Any, schema_path: Path = SCHEMA_FILE) -> None:
    """Crée les tables si elles n'existent pas (script idempotent)."""
    conn.execute(schema_path.read_text(encoding="utf-8"))
    conn.commit()


def to_db_value(value: Any) -> Any:
    """Convertit une valeur pandas/numpy en type Python accepté par le driver."""
    if value is None or value is pd.NaT:
        return None
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    if hasattr(value, "item"):  # scalaires numpy (np.float64, np.bool_, ...)
        value = value.item()
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def vehicle_rows(df: pd.DataFrame, ingested_at: datetime) -> list[tuple[Any, ...]]:
    """Prépare les tuples de paramètres pour ``UPSERT_VEHICLE_SQL``."""
    return [
        tuple(to_db_value(row[f]) for f in VEHICLE_FIELDS) + (ingested_at,)
        for row in df.to_dict("records")
    ]


def upsert_vehicles(conn: Any, df: pd.DataFrame, ingested_at: datetime) -> int:
    """Upsert des véhicules puis suppression de ceux absents du flux.

    Si le flux est vide, la table n'est pas vidée : un flux vide est plus
    probablement un incident côté source qu'une flotte réellement vide.
    """
    rows = vehicle_rows(df, ingested_at)
    with conn.cursor() as cur:
        if rows:
            cur.executemany(UPSERT_VEHICLE_SQL, rows)
            cur.execute(DELETE_STALE_SQL, (ingested_at,))
            logger.info("PostgreSQL : %d véhicules upsertés, %d supprimés", len(rows), cur.rowcount)
        else:
            logger.warning("Flux véhicules vide : vehicles_current n'est pas modifiée.")
    conn.commit()
    return len(rows)


def upsert_weather(conn: Any, record: dict[str, Any]) -> None:
    """Remplace la ligne unique de ``weather_current``."""
    conn.execute(
        UPSERT_WEATHER_SQL,
        (
            record.get("observed_at"),
            record.get("temperature_c"),
            record.get("humidity_pct"),
            record.get("precipitation_mm"),
            record.get("wind_speed_kmh"),
        ),
    )
    conn.commit()


def start_run(conn: Any, started_at: datetime) -> int:
    """Enregistre le début d'un cycle d'ingestion et renvoie son identifiant."""
    run_id = conn.execute(START_RUN_SQL, (started_at,)).fetchone()[0]
    conn.commit()
    return int(run_id)


def finish_run(
    conn: Any,
    run_id: int,
    finished_at: datetime,
    status: str,
    vehicle_count: int | None = None,
    error: str | None = None,
) -> None:
    """Met à jour la ligne ``ingestion_runs`` (status : success / failed)."""
    conn.execute(FINISH_RUN_SQL, (finished_at, status, vehicle_count, error, run_id))
    conn.commit()
