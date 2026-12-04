"""Historisation des snapshots dans Cassandra.

Le keyspace est créé par ce module avec le facteur de réplication lu dans
l'environnement (RF=1 en local, RF=3 sur Kubernetes). Les tables sont décrites
dans ``database/cassandra_init.cql``.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
from cassandra import ConsistencyLevel
from cassandra.cluster import Cluster, ExecutionProfile, EXEC_PROFILE_DEFAULT
from cassandra.concurrent import execute_concurrent_with_args
from cassandra.policies import DCAwareRoundRobinPolicy

from data_pipeline.config import Settings
from data_pipeline.load_postgres import to_db_value

logger = logging.getLogger(__name__)

CQL_FILE = Path(__file__).resolve().parents[1] / "database" / "cassandra_init.cql"

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,47}$")

SNAPSHOT_FIELDS = (
    "vehicle_id",
    "lat",
    "lon",
    "battery_pct",
    "range_km",
    "is_disabled",
    "is_reserved",
)


def _check_identifier(name: str) -> str:
    """Les noms de keyspace/DC sont insérés dans du CQL : on les valide."""
    if not _IDENTIFIER.match(name):
        raise ValueError(f"Identifiant Cassandra invalide : {name!r}")
    return name


def connect(settings: Settings) -> tuple[Cluster, Any]:
    """Ouvre une session Cassandra avec le niveau de cohérence configuré."""
    profile = ExecutionProfile(
        load_balancing_policy=DCAwareRoundRobinPolicy(local_dc=settings.cassandra_dc),
        consistency_level=ConsistencyLevel.name_to_value[settings.cassandra_consistency],
        request_timeout=30,
    )
    cluster = Cluster(
        contact_points=list(settings.cassandra_hosts),
        port=settings.cassandra_port,
        execution_profiles={EXEC_PROFILE_DEFAULT: profile},
        protocol_version=5,
    )
    return cluster, cluster.connect()


def split_cql(text: str) -> list[str]:
    """Découpe un script CQL en instructions (sans commentaires ``--``)."""
    lines = [line.split("--", 1)[0] for line in text.splitlines()]
    return [stmt.strip() for stmt in "\n".join(lines).split(";") if stmt.strip()]


def keyspace_cql(keyspace: str, dc: str, rf: int) -> str:
    return (
        f"CREATE KEYSPACE IF NOT EXISTS {_check_identifier(keyspace)} WITH replication = "
        f"{{'class': 'NetworkTopologyStrategy', '{_check_identifier(dc)}': {int(rf)}}}"
    )


def ensure_schema(session: Any, keyspace: str, dc: str, rf: int, cql_path: Path = CQL_FILE) -> None:
    """Crée le keyspace puis les tables (idempotent)."""
    session.execute(keyspace_cql(keyspace, dc, rf))
    script = cql_path.read_text(encoding="utf-8").replace("mobility.", f"{keyspace}.")
    for statement in split_cql(script):
        session.execute(statement)


def insert_snapshots(session: Any, keyspace: str, df: pd.DataFrame, snapshot_ts: datetime) -> int:
    """Insère un snapshot par véhicule (TTL de 7 jours défini sur la table)."""
    if df.empty:
        return 0
    columns = ", ".join(SNAPSHOT_FIELDS + ("snapshot_ts",))
    placeholders = ", ".join("?" * (len(SNAPSHOT_FIELDS) + 1))
    prepared = session.prepare(
        f"INSERT INTO {_check_identifier(keyspace)}.vehicle_snapshots ({columns}) VALUES ({placeholders})"
    )
    params = [
        tuple(to_db_value(row[f]) for f in SNAPSHOT_FIELDS) + (snapshot_ts,)
        for row in df.to_dict("records")
    ]
    results = execute_concurrent_with_args(session, prepared, params, concurrency=50)
    failures = [r for r in results if not r.success]
    if failures:
        raise RuntimeError(f"{len(failures)} insertions Cassandra ont échoué : {failures[0].result_or_exc}")
    logger.info("Cassandra : %d snapshots insérés", len(params))
    return len(params)


def insert_fleet_stats(
    session: Any,
    keyspace: str,
    stats: dict[str, Any],
    weather: dict[str, Any] | None,
    snapshot_ts: datetime,
) -> None:
    """Insère une ligne d'agrégats (alimente les courbes historiques)."""
    weather = weather or {}
    session.execute(
        f"""
        INSERT INTO {_check_identifier(keyspace)}.fleet_stats
            (day, snapshot_ts, total, available, disabled, reserved, critical,
             avg_battery, avg_range_km, temperature_c, precipitation_mm, wind_kmh)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            snapshot_ts.date(),
            snapshot_ts,
            stats["total"],
            stats["available"],
            stats["disabled"],
            stats["reserved"],
            stats["critical"],
            stats["avg_battery_pct"],
            stats["avg_range_km"],
            weather.get("temperature_c"),
            weather.get("precipitation_mm"),
            weather.get("wind_speed_kmh"),
        ),
    )
