from collections import namedtuple
from datetime import date, datetime, timezone
from unittest.mock import MagicMock

import psycopg
import pytest
from cassandra import InvalidRequest

from backend import db as db_module
from backend.db import Database, VehicleFilters, build_where, history_days

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


# ------------------------------------------------------------ pure helpers


def test_build_where_empty():
    assert build_where(VehicleFilters()) == ("", [])


def test_build_where_all_filters():
    where, params = build_where(VehicleFilters(10, 50, 2.5, False, "bike", "critical"))
    assert where == (
        "WHERE battery_pct >= %s AND battery_pct <= %s AND range_km >= %s "
        "AND is_available = %s AND vehicle_type = %s AND battery_level = %s"
    )
    assert params == [10, 50, 2.5, False, "bike", "critical"]


def test_build_where_never_inlines_values():
    where, params = build_where(VehicleFilters(vehicle_type="x'; DROP TABLE vehicles_current; --"))
    assert "DROP" not in where
    assert params == ["x'; DROP TABLE vehicles_current; --"]


def test_history_days():
    assert history_days(date(2026, 12, 1), date(2026, 12, 3)) == [
        date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)
    ]


@pytest.mark.parametrize("start, end", [(date(2026, 12, 2), date(2026, 12, 1)),
                                        (date(2026, 1, 1), date(2026, 3, 1))])
def test_history_days_invalid(start, end):
    with pytest.raises(ValueError):
        history_days(start, end)


# ---------------------------------------------------------- configuration


def test_database_reads_env():
    d = Database({"POSTGRES_HOST": "pg", "POSTGRES_PASSWORD": "p", "CASSANDRA_HOSTS": "a, b",
                  "CASSANDRA_KEYSPACE": "ks"})
    assert d.pg_params["host"] == "pg"
    assert d.pg_params["password"] == "p"
    assert d.cassandra_hosts == ["a", "b"]
    assert d.keyspace == "ks"


# --------------------------------------------------------------- PostgreSQL


class FakeConn:
    def __init__(self, rows=None, error=None):
        self.rows, self.error = rows or [], error
        self.executed = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        self.executed.append((sql, params))
        if self.error:
            raise self.error
        result = MagicMock()
        result.fetchall.return_value = self.rows
        return result


@pytest.fixture
def pg(monkeypatch):
    holder = {"conn": FakeConn()}
    monkeypatch.setattr(db_module.psycopg, "connect", lambda **kw: holder["conn"])
    return holder


def test_vehicles_query(pg):
    pg["conn"] = FakeConn(rows=[{"vehicle_id": "a"}])
    rows = Database({}).vehicles(VehicleFilters(min_battery=20), 100)
    assert rows == [{"vehicle_id": "a"}]
    sql, params = pg["conn"].executed[0]
    assert "WHERE battery_pct >= %s" in sql
    assert params == [20, 100]


def test_kpis_query(pg):
    pg["conn"] = FakeConn(rows=[{"total": 3}])
    assert Database({}).kpis(VehicleFilters()) == {"total": 3}
    assert "battery_pct < 20.0" in pg["conn"].executed[0][0]


def test_missing_tables_return_empty_results(pg):
    pg["conn"] = FakeConn(error=psycopg.errors.UndefinedTable("no table"))
    d = Database({})
    assert d.vehicles(VehicleFilters(), 10) == []
    assert d.kpis(VehicleFilters())["total"] == 0
    assert d.status_breakdown() == {"available": 0, "disabled": 0, "reserved": 0}
    assert d.weather() is None
    assert d.last_ingestion() is None


def test_single_row_queries(pg):
    pg["conn"] = FakeConn(rows=[{"value": 1}])
    d = Database({})
    assert d.status_breakdown() == {"value": 1}
    assert d.weather() == {"value": 1}
    assert d.last_ingestion() == {"value": 1}


def test_ping_postgres(pg):
    assert Database({}).ping_postgres() is True
    pg["conn"] = FakeConn(error=psycopg.OperationalError("refused"))
    assert Database({}).ping_postgres() is False


# ---------------------------------------------------------------- Cassandra


Row = namedtuple("Row", "snapshot_ts total")


@pytest.fixture
def cassandra(monkeypatch):
    session = MagicMock(name="session")
    cluster = MagicMock(name="cluster")
    cluster.connect.return_value = session
    factory = MagicMock(return_value=cluster)
    monkeypatch.setattr("cassandra.cluster.Cluster", factory)
    return factory, cluster, session


def test_ping_cassandra_ok_and_session_reused(cassandra):
    factory, cluster, session = cassandra
    d = Database({})
    assert d.ping_cassandra() is True
    assert d.ping_cassandra() is True
    factory.assert_called_once()


def test_ping_cassandra_failure_resets_session(cassandra):
    factory, cluster, session = cassandra
    session.execute.side_effect = RuntimeError("NoHostAvailable")
    d = Database({})
    assert d.ping_cassandra() is False
    cluster.shutdown.assert_called_once()
    assert d._session is None


def test_fleet_history_sorted_across_days(cassandra):
    _, _, session = cassandra
    later = datetime(2026, 12, 2, 8)  # naive, comme renvoyé par Cassandra
    session.execute.side_effect = [[Row(later, 5)], [Row(NOW, 3)]]
    points = Database({}).fleet_history(date(2026, 12, 1), date(2026, 12, 2))
    assert [p["total"] for p in points] == [3, 5]
    assert all(p["snapshot_ts"].tzinfo is not None for p in points)
    assert session.execute.call_count == 2
    assert "FROM mobility.fleet_stats WHERE day = %s" in session.execute.call_args.args[0]


def test_fleet_history_missing_keyspace(cassandra):
    _, _, session = cassandra
    session.execute.side_effect = InvalidRequest("Keyspace mobility does not exist")
    assert Database({}).fleet_history(date(2026, 12, 1), date(2026, 12, 1)) == []
