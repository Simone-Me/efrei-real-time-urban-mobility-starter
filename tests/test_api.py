from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.db import VehicleFilters

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

VEHICLE = {
    "vehicle_id": "a", "vehicle_type": "bike", "lat": 48.85, "lon": 2.35,
    "battery_pct": 15.0, "range_km": 4.0, "is_disabled": False, "is_reserved": False,
    "is_available": True, "battery_level": "critical", "last_reported": NOW,
}
KPIS = {"total": 1, "available": 1, "avg_battery_pct": 15.0, "critical": 1,
        "disabled": 0, "reserved": 0, "avg_range_km": 4.0}


class FakeDB:
    def __init__(self, pg=True, cassandra=True, fail=False):
        self.pg, self.cass, self.fail = pg, cassandra, fail
        self.filters = None
        self.limit = None
        self.history_args = None
        self.weather_record = {"observed_at": NOW, "temperature_c": 7.0, "humidity_pct": 80.0,
                               "precipitation_mm": 0.0, "wind_kmh": 10.0}
        self.ingestion = {"started_at": NOW, "finished_at": NOW, "status": "success", "vehicle_count": 1}

    def _maybe_fail(self):
        if self.fail:
            raise RuntimeError("db down")

    def ping_postgres(self):
        return self.pg

    def ping_cassandra(self):
        return self.cass

    def vehicles(self, filters, limit):
        self._maybe_fail()
        self.filters, self.limit = filters, limit
        return [VEHICLE]

    def kpis(self, filters):
        self._maybe_fail()
        self.filters = filters
        return KPIS

    def status_breakdown(self):
        self._maybe_fail()
        return {"available": 1, "disabled": 2, "reserved": 3}

    def fleet_history(self, start, end):
        self._maybe_fail()
        self.history_args = (start, end)
        return [{"snapshot_ts": NOW, "total": 1, "critical": 1, "avg_battery": 15.0}]

    def weather(self):
        self._maybe_fail()
        return self.weather_record

    def last_ingestion(self):
        self._maybe_fail()
        return self.ingestion


@pytest.fixture
def db():
    return FakeDB()


@pytest.fixture
def client(db):
    main.app.dependency_overrides[main.get_db] = lambda: db
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def use(db_instance):
    main.app.dependency_overrides[main.get_db] = lambda: db_instance
    return TestClient(main.app)


# -------------------------------------------------------------------- health


def test_health_ok(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "postgres": True, "cassandra": True}
    assert main.CASSANDRA_UP._value.get() == 1
    assert main.LAST_INGESTION._value.get() == NOW.timestamp()


def test_health_alias(client):
    assert client.get("/api/health").status_code == 200


@pytest.mark.parametrize("pg, cass", [(False, True), (True, False), (False, False)])
def test_health_degraded(pg, cass):
    client = use(FakeDB(pg=pg, cassandra=cass))
    r = client.get("/health")
    assert r.status_code == 503
    assert r.json()["status"] == "degraded"
    assert main.CASSANDRA_UP._value.get() == int(cass)
    main.app.dependency_overrides.clear()


def test_health_ingestion_gauge_errors_are_ignored():
    db = FakeDB()
    db.last_ingestion = lambda: (_ for _ in ()).throw(RuntimeError("x"))
    assert use(db).get("/health").status_code == 200
    main.app.dependency_overrides.clear()


def test_liveness(client):
    assert client.get("/health/live").json() == {"status": "alive"}


def test_metrics_endpoint(client):
    client.get("/health")
    body = client.get("/metrics").text
    assert "mobility_cassandra_up" in body
    assert "mobility_last_ingestion_timestamp" in body
    assert "http_requests_total" in body


# ----------------------------------------------------------------- vehicles


def test_vehicles_without_filters(client, db):
    r = client.get("/vehicles")
    assert r.status_code == 200
    assert r.json()[0]["vehicle_id"] == "a"
    assert db.filters == VehicleFilters()
    assert db.limit == 5000


def test_vehicles_all_filters(client, db):
    r = client.get("/vehicles", params={
        "min_battery": 10, "max_battery": 50, "min_range_km": 2, "available": "true",
        "vehicle_type": "bike", "battery_level": "critical", "limit": 10,
    })
    assert r.status_code == 200
    assert db.filters == VehicleFilters(10, 50, 2, True, "bike", "critical")
    assert db.limit == 10


@pytest.mark.parametrize(
    "params",
    [
        {"min_battery": -1},
        {"max_battery": 101},
        {"min_range_km": -2},
        {"limit": 0},
        {"battery_level": "empty"},
        {"available": "maybe"},
        {"min_battery": 60, "max_battery": 20},
    ],
)
def test_vehicles_invalid_filters(client, params):
    assert client.get("/vehicles", params=params).status_code == 422


def test_kpis(client, db):
    r = client.get("/kpis", params={"available": "false"})
    assert r.status_code == 200
    assert r.json() == KPIS
    assert db.filters.available is False


def test_stats_status(client):
    assert client.get("/stats/status").json() == {"available": 1, "disabled": 2, "reserved": 3}


# ------------------------------------------------------------------ history


def test_history_defaults_to_today(client, db):
    r = client.get("/history/fleet")
    assert r.status_code == 200
    today = datetime.now(timezone.utc).date()
    assert db.history_args == (today, today)
    assert r.json()["points"][0]["critical"] == 1


def test_history_range(client, db):
    r = client.get("/history/fleet", params={"start": "2026-11-20", "end": "2026-11-30"})
    assert r.status_code == 200
    assert db.history_args == (date(2026, 11, 20), date(2026, 11, 30))


@pytest.mark.parametrize(
    "params",
    [{"start": "2026-11-30", "end": "2026-11-01"}, {"start": "2026-01-01", "end": "2026-03-01"},
     {"start": "not-a-date"}],
)
def test_history_invalid(client, params):
    assert client.get("/history/fleet", params=params).status_code == 422


# --------------------------------------------------------- weather / ingest


def test_weather(client):
    r = client.get("/weather/current")
    assert r.status_code == 200
    assert r.json()["temperature_c"] == 7.0


def test_weather_missing(client, db):
    db.weather_record = None
    assert client.get("/weather/current").status_code == 404


def test_ingestion_last(client):
    r = client.get("/ingestion/last")
    assert r.status_code == 200
    assert r.json()["status"] == "success"


def test_ingestion_missing(client, db):
    db.ingestion = None
    assert client.get("/ingestion/last").status_code == 404


# ------------------------------------------------------------------- errors


@pytest.mark.parametrize(
    "path",
    ["/vehicles", "/kpis", "/stats/status", "/history/fleet", "/weather/current", "/ingestion/last"],
)
def test_database_errors_return_503(path):
    client = use(FakeDB(fail=True))
    r = client.get(path)
    assert r.status_code == 503
    assert "RuntimeError" in r.json()["detail"]
    main.app.dependency_overrides.clear()


def test_get_db_is_singleton(monkeypatch):
    main.get_db.cache_clear()
    monkeypatch.setenv("POSTGRES_PASSWORD", "x")
    assert main.get_db() is main.get_db()
    main.get_db.cache_clear()


def test_openapi_documents_endpoints(client):
    paths = client.get("/openapi.json").json()["paths"]
    for path in ["/health", "/vehicles", "/kpis", "/stats/status", "/history/fleet",
                 "/weather/current", "/ingestion/last"]:
        assert path in paths
