"""API REST FastAPI — Real-Time Urban Mobility Intelligence.

Documentation interactive : ``/docs`` (Swagger) et ``/redoc``.
"""
from __future__ import annotations

import logging
import os
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Response, status
from prometheus_client import Gauge
from prometheus_fastapi_instrumentator import Instrumentator

from backend.db import Database, VehicleFilters
from backend.schemas import (
    FleetHistory,
    FleetPoint,
    Health,
    IngestionInfo,
    Kpis,
    StatusBreakdown,
    Vehicle,
    Weather,
)

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s - %(message)s",
)
logger = logging.getLogger("backend")

app = FastAPI(
    title="Urban Mobility Intelligence API",
    version=os.environ.get("APP_VERSION", "dev"),
    description="Données de la flotte Dott à Paris (PostgreSQL) et historique (Cassandra).",
)

Instrumentator().instrument(app).expose(app, include_in_schema=False)

CASSANDRA_UP = Gauge("mobility_cassandra_up", "1 si l'API joint Cassandra, sinon 0")
POSTGRES_UP = Gauge("mobility_postgres_up", "1 si l'API joint PostgreSQL, sinon 0")
LAST_INGESTION = Gauge(
    "mobility_last_ingestion_timestamp",
    "Horodatage Unix de la dernière ingestion réussie",
)


@lru_cache
def get_db() -> Database:
    return Database()


DB = Annotated[Database, Depends(get_db)]


def vehicle_filters(
    min_battery: Annotated[float | None, Query(ge=0, le=100, description="Batterie minimale (%)")] = None,
    max_battery: Annotated[float | None, Query(ge=0, le=100, description="Batterie maximale (%)")] = None,
    min_range_km: Annotated[float | None, Query(ge=0, description="Autonomie minimale (km)")] = None,
    available: Annotated[bool | None, Query(description="Disponibilité estimée")] = None,
    vehicle_type: Annotated[str | None, Query(max_length=64)] = None,
    battery_level: Annotated[Literal["critical", "low", "ok"] | None, Query()] = None,
) -> VehicleFilters:
    if min_battery is not None and max_battery is not None and min_battery > max_battery:
        raise HTTPException(422, "min_battery doit être <= max_battery")
    return VehicleFilters(min_battery, max_battery, min_range_km, available, vehicle_type, battery_level)


Filters = Annotated[VehicleFilters, Depends(vehicle_filters)]


def _service_unavailable(exc: Exception) -> HTTPException:
    logger.exception("Erreur d'accès aux données")
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"Base de données indisponible : {type(exc).__name__}")


def _refresh_ingestion_gauge(db: Database) -> None:
    try:
        last = db.last_ingestion()
    except Exception:  # noqa: BLE001
        return
    if last and last.get("finished_at"):
        LAST_INGESTION.set(last["finished_at"].timestamp())


@app.get("/health", response_model=Health, tags=["santé"])
@app.get("/api/health", response_model=Health, include_in_schema=False)
def health(db: DB, response: Response) -> Health:
    """Readiness : 200 si PostgreSQL et Cassandra répondent, 503 sinon."""
    pg_ok = db.ping_postgres()
    cass_ok = db.ping_cassandra()
    POSTGRES_UP.set(int(pg_ok))
    CASSANDRA_UP.set(int(cass_ok))
    if pg_ok:
        _refresh_ingestion_gauge(db)
    if not (pg_ok and cass_ok):
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return Health(status="ok" if pg_ok and cass_ok else "degraded", postgres=pg_ok, cassandra=cass_ok)


@app.get("/health/live", tags=["santé"])
def health_live() -> dict[str, str]:
    """Liveness : le process répond."""
    return {"status": "alive"}


@app.get("/vehicles", response_model=list[Vehicle], tags=["véhicules"])
def list_vehicles(
    db: DB,
    filters: Filters,
    limit: Annotated[int, Query(ge=1, le=20000)] = 5000,
) -> list[dict]:
    """Véhicules courants (carte et distributions)."""
    try:
        return db.vehicles(filters, limit)
    except Exception as exc:  # noqa: BLE001
        raise _service_unavailable(exc) from exc


@app.get("/kpis", response_model=Kpis, tags=["véhicules"])
def kpis(db: DB, filters: Filters) -> dict:
    """Les 7 KPI de la flotte, avec les mêmes filtres que /vehicles."""
    try:
        return db.kpis(filters)
    except Exception as exc:  # noqa: BLE001
        raise _service_unavailable(exc) from exc


@app.get("/stats/status", response_model=StatusBreakdown, tags=["véhicules"])
def stats_status(db: DB) -> dict:
    """Répartition disponible / désactivé / réservé."""
    try:
        return db.status_breakdown()
    except Exception as exc:  # noqa: BLE001
        raise _service_unavailable(exc) from exc


@app.get("/history/fleet", response_model=FleetHistory, tags=["historique"])
def fleet_history(
    db: DB,
    start: Annotated[date | None, Query(description="YYYY-MM-DD, défaut : aujourd'hui")] = None,
    end: Annotated[date | None, Query(description="YYYY-MM-DD, défaut : start")] = None,
) -> FleetHistory:
    """Séries temporelles des agrégats (Cassandra), 31 jours maximum."""
    start = start or datetime.now(timezone.utc).date()
    end = end or start
    if end < start or (end - start) >= timedelta(days=31):
        raise HTTPException(422, "Période invalide (start <= end, 31 jours max)")
    try:
        points = db.fleet_history(start, end)
    except Exception as exc:  # noqa: BLE001
        raise _service_unavailable(exc) from exc
    return FleetHistory(start=start, end=end, points=[FleetPoint(**p) for p in points])


@app.get("/weather/current", response_model=Weather, tags=["météo"])
def weather_current(db: DB) -> dict:
    try:
        record = db.weather()
    except Exception as exc:  # noqa: BLE001
        raise _service_unavailable(exc) from exc
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Aucune donnée météo ingérée")
    return record


@app.get("/ingestion/last", response_model=IngestionInfo, tags=["pipeline"])
def ingestion_last(db: DB) -> dict:
    """Dernière ingestion réussie."""
    try:
        record = db.last_ingestion()
    except Exception as exc:  # noqa: BLE001
        raise _service_unavailable(exc) from exc
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Aucune ingestion réussie")
    if record.get("finished_at"):
        LAST_INGESTION.set(record["finished_at"].timestamp())
    return record
