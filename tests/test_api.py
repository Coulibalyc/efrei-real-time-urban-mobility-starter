from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app
from common.config import Settings
from common.db import make_engine
from data_pipeline import run

WEATHER = {"current": {"time": "2026-12-04T10:00", "temperature_2m": 6.5,
                       "relative_humidity_2m": 90, "precipitation": 0.2,
                       "wind_speed_10m": 12}}


@pytest.fixture
def client(engine, raw_vehicles):
    now = datetime.now(timezone.utc)
    for delta in (2, 0):  # deux snapshots -> historique
        run.run_once(Settings(), engine, fetch_vehicles=lambda: raw_vehicles,
                     fetch_weather=lambda lat, lon: WEATHER,
                     now=lambda d=delta: now - timedelta(hours=d))
    with TestClient(create_app(engine)) as c:
        yield c


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["database"] == "ok"


def test_health_db_down():
    app = create_app(make_engine("postgresql+psycopg://u:p@127.0.0.1:1/none"))
    r = TestClient(app).get("/api/health")
    assert r.status_code == 503 and r.json()["status"] == "degraded"


def test_vehicles_and_filters(client):
    assert client.get("/api/vehicles").json()["count"] == 4
    critical = client.get("/api/vehicles", params={"max_battery": 20}).json()
    assert [v["bike_id"] for v in critical["items"]] == ["a"]
    assert critical["items"][0]["last_reported"].endswith("+00:00")
    assert client.get("/api/vehicles", params={"available": "true"}).json()["count"] == 2
    assert client.get("/api/vehicles", params={"vehicle_type": "dott_scooter"}).json()[
        "count"] == 1
    assert client.get("/api/vehicles", params={"min_range_km": 20, "max_range_km": 30,
                                               "min_battery": 30}).json()["count"] == 1
    assert client.get("/api/vehicles", params={"battery_level": "ok"}).json()["count"] == 1
    assert client.get("/api/vehicles", params={"limit": 2}).json()["count"] == 2


def test_invalid_filters(client):
    assert client.get("/api/vehicles", params={"min_battery": 50,
                                               "max_battery": 10}).status_code == 422
    assert client.get("/api/vehicles", params={"max_battery": 150}).status_code == 422
    assert client.get("/api/vehicles", params={"battery_level": "bad"}).status_code == 422


def test_kpis(client):
    k = client.get("/api/kpis").json()
    assert (k["total"], k["available"], k["critical"], k["disabled"], k["reserved"]) == (
        4, 2, 1, 1, 1)
    assert k["avg_battery"] == 45.67 and k["last_ingestion"] is not None
    empty = client.get("/api/kpis", params={"vehicle_type": "none"}).json()
    assert empty["total"] == 0 and empty["avg_battery"] is None


def test_stats(client):
    battery = {b["bucket"]: b["count"] for b in
               client.get("/api/stats/battery-distribution").json()}
    assert battery["10-20"] == 1 and battery["90-100"] == 1 and sum(battery.values()) == 3
    ranges = {b["bucket"]: b["count"] for b in
              client.get("/api/stats/range-distribution").json()}
    assert ranges["5-10"] == 1 and ranges["40-60"] == 1
    status = {s["status"]: s["count"] for s in client.get("/api/stats/status").json()}
    assert status == {"disponible": 2, "réservé": 1, "désactivé": 1}


def test_history_types_weather(client):
    assert len(client.get("/api/history", params={"hours": 24}).json()) == 2
    assert len(client.get("/api/history", params={"hours": 1}).json()) == 1
    assert client.get("/api/vehicle-types").json() == ["dott_ebike", "dott_scooter",
                                                       "unknown"]
    assert client.get("/api/weather").json()["temperature_c"] == 6.5


def test_weather_missing(engine):
    with TestClient(create_app(engine)) as c:
        assert c.get("/api/weather").status_code == 404
        assert "mobility_last_ingestion_age_seconds -1.0" in c.get("/metrics").text


def test_metrics(client):
    client.get("/api/kpis")
    body = client.get("/metrics").text
    assert 'http_requests_total{method="GET",path="/api/kpis",status="200"}' in body
    assert "mobility_last_ingestion_age_seconds" in body


def test_metrics_db_down():
    app = create_app(make_engine("postgresql+psycopg://u:p@127.0.0.1:1/none"))
    assert TestClient(app).get("/metrics").status_code == 200
