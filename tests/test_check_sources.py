from data_pipeline import check_sources
from data_pipeline.sources.dott_api import GBFSError
from data_pipeline.sources.weather_api import WeatherAPIError

VEHICLE = {"bike_id": "b1", "lat": 48.85, "lon": 2.35, "current_fuel_percent": 0.5}
WEATHER = {"current": {"time": "2026-12-01T12:00", "temperature_2m": 7.0}}


def raise_(exc):
    def _f(*a, **k):
        raise exc
    return _f


def test_check_sources_ok(monkeypatch, capsys):
    monkeypatch.setattr(check_sources, "get_vehicles", lambda: [VEHICLE])
    monkeypatch.setattr(check_sources, "get_current_weather", lambda: WEATHER)
    assert check_sources.main() == 0
    out = capsys.readouterr().out
    assert "id=b1" in out
    assert "[OK]" in out


def test_check_sources_no_vehicle(monkeypatch, capsys):
    monkeypatch.setattr(check_sources, "get_vehicles", lambda: [])
    monkeypatch.setattr(check_sources, "get_current_weather", lambda: WEATHER)
    assert check_sources.main() == 0
    assert "Aucun véhicule" in capsys.readouterr().out


def test_check_sources_dott_error(monkeypatch):
    monkeypatch.setattr(check_sources, "get_vehicles", raise_(GBFSError("down")))
    assert check_sources.main() == 1


def test_check_sources_weather_error(monkeypatch):
    monkeypatch.setattr(check_sources, "get_vehicles", lambda: [])
    monkeypatch.setattr(check_sources, "get_current_weather", raise_(WeatherAPIError("down")))
    assert check_sources.main() == 1
