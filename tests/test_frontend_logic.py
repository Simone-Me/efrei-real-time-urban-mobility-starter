from datetime import date, datetime

import pytest
import requests

from frontend import logic


@pytest.mark.parametrize(
    "pct, color",
    [(0, logic.COLORS["critical"]), (19.9, logic.COLORS["critical"]),
     (20, logic.COLORS["low"]), (39.9, logic.COLORS["low"]),
     (40, logic.COLORS["ok"]), (100, logic.COLORS["ok"]),
     (None, logic.COLORS["unknown"]), (float("nan"), logic.COLORS["unknown"])],
)
def test_battery_color(pct, color):
    assert logic.battery_color(pct) == color


def test_colors_match_spec():
    assert logic.COLORS["critical"] == "#d62728"  # rouge
    assert logic.COLORS["low"] == "#ff7f0e"       # orange
    assert logic.COLORS["ok"] == "#2ca02c"        # vert


def test_build_query_params_defaults_send_nothing():
    filters = {"battery_range": (0, 100), "min_range_km": 0.0, "available": None,
               "vehicle_type": "Tous", "critical_only": False}
    assert logic.build_query_params(filters) == {}


def test_build_query_params_all():
    filters = {"battery_range": (10, 80), "min_range_km": 5.0, "available": True,
               "vehicle_type": "bike", "limit": 100}
    assert logic.build_query_params(filters) == {
        "min_battery": 10, "max_battery": 80, "min_range_km": 5.0,
        "available": "true", "vehicle_type": "bike", "limit": 100,
    }


def test_build_query_params_unavailable():
    assert logic.build_query_params({"available": False}) == {"available": "false"}


def test_build_query_params_critical_only_overrides_battery_range():
    filters = {"battery_range": (30, 90), "critical_only": True}
    assert logic.build_query_params(filters) == {"battery_level": "critical"}


def test_history_params():
    d1, d2 = date(2026, 12, 1), date(2026, 12, 3)
    assert logic.history_params((d1, d2)) == {"start": "2026-12-01", "end": "2026-12-03"}
    assert logic.history_params((d1,)) == {"start": "2026-12-01", "end": "2026-12-01"}
    assert logic.history_params(d1) == {"start": "2026-12-01", "end": "2026-12-01"}


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text="", json_error=False):
        self.status_code, self.payload, self.text, self.json_error = status_code, payload, text, json_error

    def json(self):
        if self.json_error:
            raise ValueError("not json")
        return self.payload


def test_fetch_json_ok(monkeypatch):
    captured = {}

    def fake_get(url, params, timeout):
        captured.update(url=url, params=params, timeout=timeout)
        return FakeResponse(payload={"total": 3})

    monkeypatch.setattr(logic.requests, "get", fake_get)
    assert logic.fetch_json("http://api/kpis", {"available": "true"}) == {"total": 3}
    assert captured == {"url": "http://api/kpis", "params": {"available": "true"}, "timeout": 10.0}


def test_fetch_json_404_returns_none(monkeypatch):
    monkeypatch.setattr(logic.requests, "get", lambda *a, **k: FakeResponse(404))
    assert logic.fetch_json("http://api/weather/current") is None


@pytest.mark.parametrize(
    "response, message",
    [(FakeResponse(503, text="db down"), "503"), (FakeResponse(200, json_error=True), "non JSON")],
)
def test_fetch_json_errors(monkeypatch, response, message):
    monkeypatch.setattr(logic.requests, "get", lambda *a, **k: response)
    with pytest.raises(logic.ApiError, match=message):
        logic.fetch_json("http://api/kpis")


def test_fetch_json_network_error(monkeypatch):
    def boom(*a, **k):
        raise requests.ConnectionError("refused")

    monkeypatch.setattr(logic.requests, "get", boom)
    with pytest.raises(logic.ApiError, match="injoignable"):
        logic.fetch_json("http://api/kpis")


def test_vehicle_popup_html():
    html = logic.vehicle_popup_html({
        "vehicle_id": "bike-1", "vehicle_type": "bike", "battery_pct": 15.0, "range_km": 4.25,
        "is_available": True, "last_reported": datetime(2026, 12, 1, 12, 0),
    })
    assert "<b>bike-1</b>" in html
    assert "Batterie : 15 %" in html
    assert "Autonomie : 4.2 km" in html or "Autonomie : 4.3 km" in html
    assert "Disponible" in html


@pytest.mark.parametrize(
    "vehicle, status",
    [({"is_disabled": True}, "Désactivé"), ({"is_reserved": True}, "Réservé")],
)
def test_vehicle_popup_status_and_missing_values(vehicle, status):
    html = logic.vehicle_popup_html({**vehicle, "battery_pct": float("nan")})
    assert status in html
    assert "Batterie : n/d" in html
    assert "Type : n/d" in html
