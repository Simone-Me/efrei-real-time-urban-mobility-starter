from datetime import datetime, timezone

import pandas as pd
import pytest

from data_pipeline.transform import (
    VEHICLE_COLUMNS,
    classify_battery,
    compute_fleet_stats,
    vehicles_to_dataframe,
    weather_to_record,
)

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
NOW_EPOCH = int(NOW.timestamp())


def bike(**overrides):
    base = {
        "bike_id": "bike-001",
        "vehicle_type_id": "dott_bicycle",
        "lat": 48.8566,
        "lon": 2.3522,
        "current_fuel_percent": 0.75,
        "current_range_meters": 30000,
        "is_disabled": False,
        "is_reserved": False,
        "last_reported": NOW_EPOCH - 60,
    }
    base.update(overrides)
    return base


# --- vehicles_to_dataframe -------------------------------------------------


def test_empty_input_returns_empty_dataframe_with_columns():
    df = vehicles_to_dataframe([], now=NOW)
    assert df.empty
    assert list(df.columns) == VEHICLE_COLUMNS


def test_non_dict_entries_only_returns_empty_dataframe():
    df = vehicles_to_dataframe(["garbage", None], now=NOW)
    assert df.empty
    assert list(df.columns) == VEHICLE_COLUMNS


def test_renaming_and_unit_conversions():
    df = vehicles_to_dataframe([bike()], now=NOW)
    row = df.iloc[0]
    assert row["vehicle_id"] == "bike-001"
    assert row["vehicle_type"] == "dott_bicycle"
    assert row["battery_pct"] == pytest.approx(75.0)
    assert row["range_km"] == pytest.approx(30.0)
    assert row["last_reported"] == pd.Timestamp(NOW_EPOCH - 60, unit="s", tz="UTC")
    assert "bike_id" not in df.columns


@pytest.mark.parametrize(
    "fuel, expected",
    [(1.5, 100.0), (-0.2, 0.0), ("abc", None), (None, None)],
)
def test_battery_is_bounded_or_nan(fuel, expected):
    df = vehicles_to_dataframe([bike(current_fuel_percent=fuel)], now=NOW)
    value = df.iloc[0]["battery_pct"]
    if expected is None:
        assert pd.isna(value)
        assert df.iloc[0]["battery_level"] == "unknown"
    else:
        assert value == expected


def test_missing_optional_fields_get_defaults():
    raw = [{"bike_id": "b1", "lat": 48.85, "lon": 2.35}]
    row = vehicles_to_dataframe(raw, now=NOW).iloc[0]
    assert pd.isna(row["battery_pct"])
    assert pd.isna(row["range_km"])
    assert pd.isna(row["last_reported"])
    assert not row["is_disabled"]
    assert not row["is_reserved"]
    assert row["is_available"]


@pytest.mark.parametrize(
    "value, expected",
    [(True, True), (False, False), (1, True), (0, False), ("true", True),
     ("False", False), (None, False), (float("nan"), False), ([1], False)],
)
def test_boolean_conversion(value, expected):
    row = vehicles_to_dataframe([bike(is_disabled=value)], now=NOW).iloc[0]
    assert bool(row["is_disabled"]) is expected


def test_future_last_reported_is_removed():
    row = vehicles_to_dataframe([bike(last_reported=NOW_EPOCH + 3600)], now=NOW).iloc[0]
    assert pd.isna(row["last_reported"])


def test_rows_without_id_are_dropped():
    raw = [bike(bike_id=None), bike(bike_id="  "), bike(bike_id="ok")]
    df = vehicles_to_dataframe(raw, now=NOW)
    assert df["vehicle_id"].tolist() == ["ok"]


@pytest.mark.parametrize(
    "lat, lon",
    [(48.5, 2.35), (49.2, 2.35), (48.85, 1.9), (48.85, 2.8), (None, 2.35), ("x", 2.35)],
)
def test_rows_outside_paris_are_dropped(lat, lon):
    assert vehicles_to_dataframe([bike(lat=lat, lon=lon)], now=NOW).empty


def test_duplicates_keep_most_recent_report():
    raw = [
        bike(current_fuel_percent=0.9, last_reported=NOW_EPOCH - 10),
        bike(current_fuel_percent=0.1, last_reported=NOW_EPOCH - 500),
        bike(current_fuel_percent=0.5, last_reported=None),
    ]
    df = vehicles_to_dataframe(raw, now=NOW)
    assert len(df) == 1
    assert df.iloc[0]["battery_pct"] == pytest.approx(90.0)


@pytest.mark.parametrize(
    "disabled, reserved, available",
    [(False, False, True), (True, False, False), (False, True, False), (True, True, False)],
)
def test_is_available(disabled, reserved, available):
    row = vehicles_to_dataframe(
        [bike(is_disabled=disabled, is_reserved=reserved)], now=NOW
    ).iloc[0]
    assert bool(row["is_available"]) is available


def test_default_now_is_used_when_not_given():
    df = vehicles_to_dataframe([bike()])
    assert len(df) == 1


# --- classify_battery ------------------------------------------------------


@pytest.mark.parametrize(
    "pct, level",
    [(0, "critical"), (19.9, "critical"), (20, "low"), (39.9, "low"),
     (40, "ok"), (100, "ok"), (None, "unknown"), (float("nan"), "unknown")],
)
def test_classify_battery(pct, level):
    assert classify_battery(pct) == level


# --- compute_fleet_stats ---------------------------------------------------


def test_fleet_stats():
    raw = [
        bike(bike_id="a", current_fuel_percent=0.10, current_range_meters=5000),
        bike(bike_id="b", current_fuel_percent=0.50, current_range_meters=25000,
             is_disabled=True),
        bike(bike_id="c", current_fuel_percent=None, current_range_meters=None,
             is_reserved=True),
    ]
    stats = compute_fleet_stats(vehicles_to_dataframe(raw, now=NOW))
    assert stats == {
        "total": 3,
        "available": 1,
        "avg_battery_pct": 30.0,
        "critical": 1,
        "disabled": 1,
        "reserved": 1,
        "avg_range_km": 15.0,
    }
    assert all(isinstance(stats[k], int) for k in ("total", "available", "critical"))


def test_fleet_stats_empty():
    stats = compute_fleet_stats(vehicles_to_dataframe([], now=NOW))
    assert stats["total"] == 0
    assert stats["avg_battery_pct"] is None
    assert stats["avg_range_km"] is None


def test_fleet_stats_all_batteries_missing():
    df = vehicles_to_dataframe([bike(current_fuel_percent=None)], now=NOW)
    assert compute_fleet_stats(df)["avg_battery_pct"] is None


# --- weather_to_record -----------------------------------------------------


def test_weather_to_record_api_payload():
    payload = {
        "latitude": 48.8566,
        "longitude": 2.3522,
        "utc_offset_seconds": 3600,
        "current": {
            "time": "2026-12-01T18:00",
            "temperature_2m": 7.0,
            "relative_humidity_2m": 85,
            "precipitation": 0.2,
            "wind_speed_10m": 10.0,
        },
    }
    record = weather_to_record(payload)
    assert record == {
        "observed_at": datetime(2026, 12, 1, 17, 0, tzinfo=timezone.utc),
        "latitude": 48.8566,
        "longitude": 2.3522,
        "temperature_c": 7.0,
        "humidity_pct": 85.0,
        "precipitation_mm": 0.2,
        "wind_speed_kmh": 10.0,
    }


def test_weather_to_record_flat_payload_and_missing_values():
    payload = {"latitude": "x", "temperature_2m": 8.0, "precipitation": None}
    record = weather_to_record(payload)
    assert record["temperature_c"] == 8.0
    assert record["latitude"] is None
    assert record["precipitation_mm"] is None
    assert record["observed_at"] is None


def test_weather_to_record_aware_and_invalid_time():
    aware = weather_to_record({"current": {"time": "2026-12-01T18:00+01:00"}})
    assert aware["observed_at"] == datetime(2026, 12, 1, 17, 0, tzinfo=timezone.utc)
    invalid = weather_to_record({"current": {"time": "not-a-date"}})
    assert invalid["observed_at"] is None


@pytest.mark.parametrize("payload", [None, [], {"latitude": 48.8}, {"current": "bad"}])
def test_weather_to_record_invalid_payload(payload):
    with pytest.raises(ValueError):
        weather_to_record(payload)
