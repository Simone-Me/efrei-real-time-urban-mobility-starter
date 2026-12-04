from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from data_pipeline import run
from data_pipeline.config import ConfigError, load_settings
from data_pipeline.sources.dott_api import GBFSError
from data_pipeline.sources.weather_api import WeatherAPIError

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
SETTINGS = load_settings({"POSTGRES_PASSWORD": "x", "DB_CONNECT_ATTEMPTS": "3", "DB_CONNECT_DELAY_S": "0"})

VEHICLES = [
    {"bike_id": "a", "lat": 48.85, "lon": 2.35, "current_fuel_percent": 0.1,
     "current_range_meters": 4000, "last_reported": int(NOW.timestamp()) - 30},
    {"bike_id": "b", "lat": 48.86, "lon": 2.36, "current_fuel_percent": 0.8,
     "is_reserved": True, "last_reported": int(NOW.timestamp()) - 30},
]
WEATHER = {"latitude": 48.85, "longitude": 2.35, "utc_offset_seconds": 3600,
           "current": {"time": "2026-12-01T13:00", "temperature_2m": 6.5}}


@pytest.fixture
def fakes(monkeypatch):
    """Remplace les loaders par des mocks et renvoie (deps, pg, session, cluster, calls)."""
    pg = MagicMock(name="pg")
    session = MagicMock(name="session")
    cluster = MagicMock(name="cluster")
    loaders = MagicMock(name="loaders")

    for name in ("ensure_schema", "start_run", "upsert_vehicles", "upsert_weather", "finish_run"):
        monkeypatch.setattr(run.load_postgres, name, getattr(loaders, f"pg_{name}"))
    loaders.pg_start_run.return_value = 7
    for name in ("ensure_schema", "insert_snapshots", "insert_fleet_stats"):
        monkeypatch.setattr(run.load_cassandra, name, getattr(loaders, f"cass_{name}"))

    deps = run.Dependencies(
        fetch_vehicles=lambda: VEHICLES,
        fetch_weather=lambda **kw: WEATHER,
        pg_connect=lambda s: pg,
        cassandra_connect=lambda s: (cluster, session),
        sleep=lambda s: None,
        clock=lambda: NOW,
    )
    return deps, pg, session, cluster, loaders


def test_full_cycle_success(fakes):
    deps, pg, session, cluster, loaders = fakes
    assert run.run_once(SETTINGS, deps) == 0

    df = loaders.pg_upsert_vehicles.call_args.args[1]
    assert list(df["vehicle_id"]) == ["a", "b"]
    weather_record = loaders.pg_upsert_weather.call_args.args[1]
    assert weather_record["temperature_c"] == 6.5
    loaders.cass_ensure_schema.assert_called_once_with(session, "mobility", "datacenter1", 1)
    stats = loaders.cass_insert_fleet_stats.call_args.args[2]
    assert stats["total"] == 2 and stats["critical"] == 1 and stats["reserved"] == 1
    loaders.pg_finish_run.assert_called_once_with(pg, 7, NOW, "success", vehicle_count=2)
    cluster.shutdown.assert_called_once()
    pg.close.assert_called_once()


def test_weather_failure_does_not_stop_cycle(fakes):
    deps, pg, *_, loaders = fakes

    def broken_weather(**kw):
        raise WeatherAPIError("down")

    deps.fetch_weather = broken_weather
    assert run.run_once(SETTINGS, deps) == 0
    loaders.pg_upsert_weather.assert_not_called()
    assert loaders.cass_insert_fleet_stats.call_args.args[3] is None


def test_weather_payload_invalid_is_tolerated(fakes):
    deps, *_, loaders = fakes
    deps.fetch_weather = lambda **kw: {"latitude": 1}
    assert run.run_once(SETTINGS, deps) == 0
    loaders.pg_upsert_weather.assert_not_called()


def test_dott_failure_marks_run_failed(fakes):
    deps, pg, session, cluster, loaders = fakes

    def broken():
        raise GBFSError("Dott HS")

    deps.fetch_vehicles = broken
    assert run.run_once(SETTINGS, deps) == 1
    args, kwargs = loaders.pg_finish_run.call_args
    assert args[3] == "failed"
    assert "Dott HS" in kwargs["error"]
    pg.rollback.assert_called_once()
    loaders.cass_insert_snapshots.assert_not_called()
    cluster.shutdown.assert_not_called()
    pg.close.assert_called_once()


def test_cassandra_failure_marks_run_failed(fakes):
    deps, pg, session, cluster, loaders = fakes
    loaders.cass_insert_snapshots.side_effect = RuntimeError("write timeout")
    assert run.run_once(SETTINGS, deps) == 1
    assert "RuntimeError: write timeout" in loaders.pg_finish_run.call_args.kwargs["error"]
    cluster.shutdown.assert_called_once()


def test_failure_before_run_id_is_not_recorded(fakes):
    deps, pg, *_, loaders = fakes
    loaders.pg_ensure_schema.side_effect = RuntimeError("no rights")
    assert run.run_once(SETTINGS, deps) == 1
    loaders.pg_finish_run.assert_not_called()


def test_failure_while_recording_failure_is_swallowed(fakes):
    deps, pg, *_, loaders = fakes
    deps.fetch_vehicles = MagicMock(side_effect=GBFSError("x"))
    loaders.pg_finish_run.side_effect = RuntimeError("db gone")
    assert run.run_once(SETTINGS, deps) == 1


def test_postgres_connection_retried(fakes):
    deps, pg, *_ = fakes
    attempts = []

    def flaky(settings):
        attempts.append(1)
        if len(attempts) < 3:
            raise ConnectionError("not yet")
        return pg

    deps.pg_connect = flaky
    assert run.run_once(SETTINGS, deps) == 0
    assert len(attempts) == 3


def test_with_retries_gives_up():
    sleeps = []
    action = MagicMock(side_effect=ConnectionError("down"))
    with pytest.raises(ConnectionError):
        run.with_retries(action, attempts=3, delay_s=5, what="test", sleep=sleeps.append)
    assert action.call_count == 3
    assert sleeps == [5, 5]


def test_default_dependencies():
    deps = run.Dependencies()
    assert deps.fetch_vehicles is run.get_vehicles
    assert deps.clock().tzinfo is not None


def test_main_success(monkeypatch):
    monkeypatch.setenv("POSTGRES_PASSWORD", "x")
    monkeypatch.setattr(run, "run_once", lambda settings: 0)
    assert run.main() == 0


def test_main_bad_config(monkeypatch):
    def bad():
        raise ConfigError("POSTGRES_PASSWORD est obligatoire.")

    monkeypatch.setattr(run, "load_settings", bad)
    assert run.main() == 2
