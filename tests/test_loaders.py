from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytest

from data_pipeline import load_cassandra, load_postgres
from data_pipeline.config import load_settings
from data_pipeline.transform import vehicles_to_dataframe

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
SETTINGS = load_settings({"POSTGRES_PASSWORD": "x", "CASSANDRA_HOSTS": "c0,c1", "CASSANDRA_RF": "3"})


def sample_df():
    raw = [
        {"bike_id": "a", "vehicle_type_id": "bike", "lat": 48.85, "lon": 2.35,
         "current_fuel_percent": 0.5, "current_range_meters": 20000,
         "last_reported": int(NOW.timestamp()) - 60},
        {"bike_id": "b", "lat": 48.86, "lon": 2.36},
    ]
    return vehicles_to_dataframe(raw, now=NOW)


# ------------------------------------------------------------- PostgreSQL


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, None),
        (pd.NaT, None),
        (np.float64("nan"), None),
        (float("nan"), None),
        (np.float64(1.5), 1.5),
        (np.bool_(True), True),
        (np.int64(3), 3),
        ("x", "x"),
    ],
)
def test_to_db_value(value, expected):
    result = load_postgres.to_db_value(value)
    assert result == expected
    assert type(result) is type(expected)


def test_to_db_value_timestamp():
    ts = pd.Timestamp("2026-12-01T10:00:00Z")
    result = load_postgres.to_db_value(ts)
    assert type(result) is datetime
    assert result == ts.to_pydatetime()


def test_vehicle_rows_are_plain_python():
    rows = load_postgres.vehicle_rows(sample_df(), NOW)
    assert len(rows) == 2
    first = rows[0]
    assert first[0] == "a"
    assert first[-1] == NOW
    assert len(first) == len(load_postgres.VEHICLE_FIELDS) + 1
    assert rows[1][4] is None  # battery_pct absent -> NULL
    assert all(not isinstance(v, (np.generic, pd.Timestamp)) for row in rows for v in row)


def test_upsert_sql_shape():
    sql = load_postgres.UPSERT_VEHICLE_SQL
    assert "ON CONFLICT (vehicle_id) DO UPDATE" in sql
    assert sql.count("%s") == len(load_postgres.VEHICLE_FIELDS) + 1
    assert "vehicle_id = EXCLUDED" not in sql


def test_connect_uses_settings(monkeypatch):
    calls = {}
    monkeypatch.setattr(load_postgres.psycopg, "connect", lambda **kw: calls.update(kw) or "conn")
    assert load_postgres.connect(SETTINGS) == "conn"
    assert calls["host"] == "postgres"
    assert calls["password"] == "x"


def test_ensure_schema_executes_file(tmp_path):
    schema = tmp_path / "schema.sql"
    schema.write_text("CREATE TABLE t (id int);", encoding="utf-8")
    conn = MagicMock()
    load_postgres.ensure_schema(conn, schema)
    conn.execute.assert_called_once_with("CREATE TABLE t (id int);")
    conn.commit.assert_called_once()


def test_real_schema_file_exists():
    assert "vehicles_current" in load_postgres.SCHEMA_FILE.read_text(encoding="utf-8")


def test_upsert_vehicles_then_delete_stale():
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.rowcount = 4
    count = load_postgres.upsert_vehicles(conn, sample_df(), NOW)
    assert count == 2
    sql, rows = cur.executemany.call_args.args
    assert sql == load_postgres.UPSERT_VEHICLE_SQL
    assert len(rows) == 2
    cur.execute.assert_called_once_with(load_postgres.DELETE_STALE_SQL, (NOW,))
    conn.commit.assert_called_once()


def test_upsert_vehicles_empty_feed_keeps_table():
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    assert load_postgres.upsert_vehicles(conn, vehicles_to_dataframe([]), NOW) == 0
    cur.executemany.assert_not_called()
    cur.execute.assert_not_called()


def test_upsert_weather():
    conn = MagicMock()
    record = {"observed_at": NOW, "temperature_c": 7.0, "humidity_pct": 80.0,
              "precipitation_mm": 0.0, "wind_speed_kmh": 12.0}
    load_postgres.upsert_weather(conn, record)
    sql, params = conn.execute.call_args.args
    assert "weather_current" in sql
    assert params == (NOW, 7.0, 80.0, 0.0, 12.0)
    conn.commit.assert_called_once()


def test_start_and_finish_run():
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = (42,)
    assert load_postgres.start_run(conn, NOW) == 42
    load_postgres.finish_run(conn, 42, NOW, "failed", error="boom")
    sql, params = conn.execute.call_args.args
    assert "UPDATE ingestion_runs" in sql
    assert params == (NOW, "failed", None, "boom", 42)


# -------------------------------------------------------------- Cassandra


def test_split_cql_removes_comments():
    text = "-- comment ; with semicolon\nCREATE TABLE a (x int); -- trailing\n\nCREATE TABLE b (y int);\n"
    assert load_cassandra.split_cql(text) == ["CREATE TABLE a (x int)", "CREATE TABLE b (y int)"]


def test_real_cql_file_has_two_tables():
    statements = load_cassandra.split_cql(load_cassandra.CQL_FILE.read_text(encoding="utf-8"))
    assert len(statements) == 2
    assert all(s.startswith("CREATE TABLE IF NOT EXISTS mobility.") for s in statements)


def test_keyspace_cql():
    cql = load_cassandra.keyspace_cql("mobility", "datacenter1", 3)
    assert "NetworkTopologyStrategy" in cql
    assert "'datacenter1': 3" in cql


@pytest.mark.parametrize("bad", ["drop table x;", "1abc", "a-b", ""])
def test_keyspace_cql_rejects_bad_identifiers(bad):
    with pytest.raises(ValueError):
        load_cassandra.keyspace_cql(bad, "datacenter1", 3)


def test_ensure_schema_rewrites_keyspace():
    session = MagicMock()
    load_cassandra.ensure_schema(session, "test_ks", "dc1", 1)
    statements = [c.args[0] for c in session.execute.call_args_list]
    assert statements[0].startswith("CREATE KEYSPACE IF NOT EXISTS test_ks")
    assert len(statements) == 3
    assert all("test_ks." in s for s in statements[1:])


def test_connect_builds_cluster(monkeypatch):
    created = {}

    class FakeCluster:
        def __init__(self, **kwargs):
            created.update(kwargs)

        def connect(self):
            return "session"

    monkeypatch.setattr(load_cassandra, "Cluster", FakeCluster)
    cluster, session = load_cassandra.connect(SETTINGS)
    assert session == "session"
    assert created["contact_points"] == ["c0", "c1"]
    assert created["port"] == 9042


def test_insert_snapshots(monkeypatch):
    session = MagicMock()
    captured = {}

    def fake_concurrent(sess, stmt, params, concurrency):
        captured["params"] = params
        return [SimpleNamespace(success=True, result_or_exc=None) for _ in params]

    monkeypatch.setattr(load_cassandra, "execute_concurrent_with_args", fake_concurrent)
    assert load_cassandra.insert_snapshots(session, "mobility", sample_df(), NOW) == 2
    insert = session.prepare.call_args.args[0]
    assert insert.startswith("INSERT INTO mobility.vehicle_snapshots")
    assert captured["params"][0][0] == "a"
    assert captured["params"][0][-1] == NOW


def test_insert_snapshots_empty():
    session = MagicMock()
    assert load_cassandra.insert_snapshots(session, "mobility", vehicles_to_dataframe([]), NOW) == 0
    session.prepare.assert_not_called()


def test_insert_snapshots_failure(monkeypatch):
    monkeypatch.setattr(
        load_cassandra,
        "execute_concurrent_with_args",
        lambda *a, **k: [SimpleNamespace(success=False, result_or_exc="timeout")],
    )
    with pytest.raises(RuntimeError, match="timeout"):
        load_cassandra.insert_snapshots(MagicMock(), "mobility", sample_df(), NOW)


def test_insert_fleet_stats():
    session = MagicMock()
    stats = {"total": 2, "available": 1, "disabled": 1, "reserved": 0, "critical": 0,
             "avg_battery_pct": 50.0, "avg_range_km": 20.0}
    load_cassandra.insert_fleet_stats(session, "mobility", stats, {"temperature_c": 7.0}, NOW)
    params = session.execute.call_args.args[1]
    assert params[0] == NOW.date()
    assert params[2] == 2
    assert params[9] == 7.0
    assert params[10] is None


def test_insert_fleet_stats_without_weather():
    session = MagicMock()
    stats = {"total": 0, "available": 0, "disabled": 0, "reserved": 0, "critical": 0,
             "avg_battery_pct": None, "avg_range_km": None}
    load_cassandra.insert_fleet_stats(session, "mobility", stats, None, NOW)
    assert session.execute.call_args.args[1][9:] == (None, None, None)
