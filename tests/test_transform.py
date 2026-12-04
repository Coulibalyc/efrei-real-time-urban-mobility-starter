import math
from datetime import timezone

import pandas as pd
import pytest

from data_pipeline import transform as t


@pytest.mark.parametrize("value,expected", [
    (0.5, 50.0), (0, 0.0), (1, 100.0), (75, 75.0), ("0.2", 20.0),
    (150, None), (-0.1, None), (None, None), ("abc", None), (float("nan"), None),
])
def test_normalize_battery(value, expected):
    assert t.normalize_battery(value) == expected


@pytest.mark.parametrize("value,expected", [
    (12345, 12.35), (0, 0.0), (-5, None), (None, None), ("x", None), (float("nan"), None),
])
def test_normalize_range_km(value, expected):
    assert t.normalize_range_km(value) == expected


@pytest.mark.parametrize("pct,level", [
    (5, "critical"), (19.9, "critical"), (20, "low"), (39.9, "low"), (40, "ok"),
    (None, "unknown"), (float("nan"), "unknown"),
])
def test_battery_level(pct, level):
    assert t.battery_level(pct) == level


def test_to_datetime_variants():
    assert t._to_datetime(0).tzinfo == timezone.utc
    assert t._to_datetime("2026-12-04T10:00:00").tzinfo == timezone.utc
    assert t._to_datetime("2026-12-04T10:00:00+01:00").utcoffset().seconds == 3600
    assert t._to_datetime(None) is None
    assert t._to_datetime(float("nan")) is None
    assert t._to_datetime("pas une date") is None


def test_to_bool_variants():
    assert t._to_bool(True) is True
    assert t._to_bool(1) is True
    assert t._to_bool("TRUE") is True
    assert t._to_bool("0") is False
    assert t._to_bool(None) is False


def test_clean_vehicles_rules(raw_vehicles):
    df = t.clean_vehicles(raw_vehicles)
    assert sorted(df["bike_id"]) == ["a", "b", "c", "d"]  # invalides + doublon retirés
    a = df.set_index("bike_id").loc["a"]
    assert a["battery_pct"] == 12.0 and a["range_km"] == 8.0  # version la plus récente
    assert a["battery_level"] == "critical" and bool(a["is_available"])
    b = df.set_index("bike_id").loc["b"]
    assert bool(b["is_reserved"]) and not bool(b["is_available"])
    d = df.set_index("bike_id").loc["d"]
    assert math.isnan(d["battery_pct"]) and d["vehicle_type_id"] == "unknown"
    assert d["battery_level"] == "unknown"
    assert list(df.columns) == t.VEHICLE_COLUMNS


def test_clean_vehicles_empty_and_missing_columns():
    assert t.clean_vehicles([]).empty
    df = t.clean_vehicles([{"bike_id": "z", "lat": 48.85, "lon": 2.35}])
    assert len(df) == 1 and bool(df.loc[0, "is_available"])


def test_compute_kpis(raw_vehicles):
    k = t.compute_kpis(t.clean_vehicles(raw_vehicles))
    assert k == {"total": 4, "available": 2, "critical": 1, "disabled": 1, "reserved": 1,
                 "avg_battery": round((12 + 35 + 90) / 3, 2),
                 "avg_range_km": round((8 + 21 + 55) / 3, 2)}


def test_compute_kpis_empty_and_all_null():
    assert t.compute_kpis(pd.DataFrame(columns=t.VEHICLE_COLUMNS))["total"] == 0
    df = t.clean_vehicles([{"bike_id": "z", "lat": 48.85, "lon": 2.35}])
    k = t.compute_kpis(df)
    assert k["avg_battery"] is None and k["avg_range_km"] is None


def test_parse_weather():
    w = t.parse_weather({"current": {"time": "2026-12-04T10:00", "temperature_2m": 7,
                                     "relative_humidity_2m": "80", "precipitation": None}})
    assert w == {"observed_at": "2026-12-04T10:00", "temperature_c": 7.0,
                 "humidity_pct": 80.0, "precipitation_mm": None, "wind_kmh": None}
    assert t.parse_weather({})["temperature_c"] is None
