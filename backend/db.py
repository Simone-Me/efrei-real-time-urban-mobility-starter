"""Accès aux données : PostgreSQL (données courantes) et Cassandra (historique).

L'API ne fait que lire. Les tables sont créées par le pipeline ETL : si elles
n'existent pas encore, les requêtes renvoient des résultats vides.
"""
from __future__ import annotations

import logging
import os
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta, timezone
from typing import Any

import psycopg
from psycopg.rows import dict_row

logger = logging.getLogger(__name__)

CRITICAL_BATTERY = 20.0
MAX_HISTORY_DAYS = 31


@dataclass(frozen=True)
class VehicleFilters:
    min_battery: float | None = None
    max_battery: float | None = None
    min_range_km: float | None = None
    available: bool | None = None
    vehicle_type: str | None = None
    battery_level: str | None = None


def build_where(filters: VehicleFilters) -> tuple[str, list[Any]]:
    """Construit la clause WHERE paramétrée (jamais de concaténation de valeurs)."""
    clauses: list[str] = []
    params: list[Any] = []
    if filters.min_battery is not None:
        clauses.append("battery_pct >= %s")
        params.append(filters.min_battery)
    if filters.max_battery is not None:
        clauses.append("battery_pct <= %s")
        params.append(filters.max_battery)
    if filters.min_range_km is not None:
        clauses.append("range_km >= %s")
        params.append(filters.min_range_km)
    if filters.available is not None:
        clauses.append("is_available = %s")
        params.append(filters.available)
    if filters.vehicle_type:
        clauses.append("vehicle_type = %s")
        params.append(filters.vehicle_type)
    if filters.battery_level:
        clauses.append("battery_level = %s")
        params.append(filters.battery_level)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where, params


def history_days(start: date, end: date) -> list[date]:
    """Liste des partitions journalières à interroger (bornée à 31 jours)."""
    if end < start:
        raise ValueError("end doit être postérieure ou égale à start")
    if (end - start).days >= MAX_HISTORY_DAYS:
        raise ValueError(f"La période ne peut pas dépasser {MAX_HISTORY_DAYS} jours")
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


VEHICLES_SQL = """
SELECT vehicle_id, vehicle_type, lat, lon, battery_pct, range_km, is_disabled,
       is_reserved, is_available, battery_level, last_reported
FROM vehicles_current {where}
ORDER BY vehicle_id
LIMIT %s
"""

KPIS_SQL = """
SELECT count(*)                                         AS total,
       count(*) FILTER (WHERE is_available)             AS available,
       round(avg(battery_pct)::numeric, 1)::float       AS avg_battery_pct,
       count(*) FILTER (WHERE battery_pct < {critical}) AS critical,
       count(*) FILTER (WHERE is_disabled)              AS disabled,
       count(*) FILTER (WHERE is_reserved)              AS reserved,
       round(avg(range_km)::numeric, 1)::float          AS avg_range_km
FROM vehicles_current {where}
"""

STATUS_SQL = """
SELECT count(*) FILTER (WHERE is_available) AS available,
       count(*) FILTER (WHERE is_disabled)  AS disabled,
       count(*) FILTER (WHERE is_reserved)  AS reserved
FROM vehicles_current
"""

WEATHER_SQL = """
SELECT observed_at, temperature_c, humidity_pct, precipitation_mm, wind_kmh
FROM weather_current WHERE id = 1
"""

LAST_INGESTION_SQL = """
SELECT started_at, finished_at, status, vehicle_count
FROM ingestion_runs WHERE status = 'success'
ORDER BY finished_at DESC LIMIT 1
"""

FLEET_HISTORY_CQL = (
    "SELECT snapshot_ts, total, available, critical, avg_battery, avg_range_km, "
    "temperature_c, precipitation_mm, wind_kmh FROM {keyspace}.fleet_stats WHERE day = %s"
)


class Database:
    """Lit PostgreSQL (une connexion par requête) et Cassandra (session partagée)."""

    def __init__(self, env: Mapping[str, str] | None = None) -> None:
        env = os.environ if env is None else env
        self.pg_params = {
            "host": env.get("POSTGRES_HOST", "postgres"),
            "port": int(env.get("POSTGRES_PORT", "5432")),
            "dbname": env.get("POSTGRES_DB", "mobility"),
            "user": env.get("POSTGRES_USER", "mobility"),
            "password": env.get("POSTGRES_PASSWORD", ""),
            "connect_timeout": 5,
        }
        self.cassandra_hosts = [h.strip() for h in env.get("CASSANDRA_HOSTS", "cassandra").split(",") if h.strip()]
        self.cassandra_port = int(env.get("CASSANDRA_PORT", "9042"))
        self.cassandra_dc = env.get("CASSANDRA_DC", "datacenter1")
        self.keyspace = env.get("CASSANDRA_KEYSPACE", "mobility")
        self._cluster: Any = None
        self._session: Any = None
        self._lock = threading.Lock()

    # ---------------------------------------------------------- PostgreSQL
    def _pg_query(self, sql: str, params: list[Any] | tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with psycopg.connect(**self.pg_params, row_factory=dict_row) as conn:
            try:
                return conn.execute(sql, params).fetchall()
            except psycopg.errors.UndefinedTable:
                logger.warning("Table absente : le pipeline ETL n'a pas encore tourné.")
                return []

    def ping_postgres(self) -> bool:
        try:
            self._pg_query("SELECT 1")
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("PostgreSQL injoignable : %s", exc)
            return False

    def vehicles(self, filters: VehicleFilters, limit: int) -> list[dict[str, Any]]:
        where, params = build_where(filters)
        return self._pg_query(VEHICLES_SQL.format(where=where), [*params, limit])

    def kpis(self, filters: VehicleFilters) -> dict[str, Any]:
        where, params = build_where(filters)
        rows = self._pg_query(KPIS_SQL.format(where=where, critical=CRITICAL_BATTERY), params)
        return rows[0] if rows else {
            "total": 0, "available": 0, "avg_battery_pct": None, "critical": 0,
            "disabled": 0, "reserved": 0, "avg_range_km": None,
        }

    def status_breakdown(self) -> dict[str, int]:
        rows = self._pg_query(STATUS_SQL)
        return rows[0] if rows else {"available": 0, "disabled": 0, "reserved": 0}

    def weather(self) -> dict[str, Any] | None:
        rows = self._pg_query(WEATHER_SQL)
        return rows[0] if rows else None

    def last_ingestion(self) -> dict[str, Any] | None:
        rows = self._pg_query(LAST_INGESTION_SQL)
        return rows[0] if rows else None

    # ----------------------------------------------------------- Cassandra
    def _cassandra_session(self) -> Any:
        with self._lock:
            if self._session is None:
                from cassandra.cluster import Cluster
                from cassandra.policies import DCAwareRoundRobinPolicy

                self._cluster = Cluster(
                    contact_points=self.cassandra_hosts,
                    port=self.cassandra_port,
                    load_balancing_policy=DCAwareRoundRobinPolicy(local_dc=self.cassandra_dc),
                    protocol_version=5,
                    connect_timeout=5,
                )
                self._session = self._cluster.connect()
            return self._session

    def _reset_cassandra(self) -> None:
        with self._lock:
            if self._cluster is not None:
                self._cluster.shutdown()
            self._cluster = None
            self._session = None

    def ping_cassandra(self) -> bool:
        try:
            self._cassandra_session().execute("SELECT release_version FROM system.local")
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("Cassandra injoignable : %s", exc)
            self._reset_cassandra()
            return False

    def fleet_history(self, start: date, end: date) -> list[dict[str, Any]]:
        from cassandra import InvalidRequest

        days = history_days(start, end)
        session = self._cassandra_session()
        query = FLEET_HISTORY_CQL.format(keyspace=self.keyspace)
        points: list[dict[str, Any]] = []
        try:
            for day in days:
                points.extend(dict(row._asdict()) for row in session.execute(query, (day,)))
        except InvalidRequest as exc:  # keyspace/table pas encore créés par l'ETL
            logger.warning("Historique indisponible : %s", exc)
            return []
        for point in points:  # Cassandra renvoie des timestamps UTC sans fuseau
            if point["snapshot_ts"].tzinfo is None:
                point["snapshot_ts"] = point["snapshot_ts"].replace(tzinfo=timezone.utc)
        return sorted(points, key=lambda p: p["snapshot_ts"])
