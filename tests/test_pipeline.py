from datetime import date

import pytest
from sqlalchemy import func, select

from common.config import Settings
from common.db import snapshot_kpis, vehicles_current, weather_current
from data_pipeline import load_cassandra, run
from starter.api.dott_api import GBFSError
from starter.api.weather_api import WeatherAPIError
from tests.conftest import SNAPSHOT_TS

WEATHER = {"current": {"time": "2026-12-04T10:00", "temperature_2m": 6.5,
                       "relative_humidity_2m": 90, "precipitation": 0.2,
                       "wind_speed_10m": 12}}


class FakeFuture:
    def result(self):
        return None


class FakeSession:
    def __init__(self):
        self.executed, self.prepared = [], []

    def execute(self, query, params=None):
        self.executed.append((query, params))

    def prepare(self, query):
        self.prepared.append(query)
        return query

    def execute_async(self, query, params):
        self.executed.append((query, params))
        return FakeFuture()


def count(engine, table):
    with engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(table)).scalar()


def test_run_once_loads_postgres_and_cassandra(engine, raw_vehicles):
    session = FakeSession()
    summary = run.run_once(Settings(), engine, session,
                           fetch_vehicles=lambda: raw_vehicles,
                           fetch_weather=lambda lat, lon: WEATHER,
                           now=lambda: SNAPSHOT_TS)
    assert summary["raw"] == 8 and summary["valid"] == 4 and summary["cassandra_rows"] == 4
    assert count(engine, vehicles_current) == 4
    assert count(engine, snapshot_kpis) == 1
    assert count(engine, weather_current) == 1
    first_row = session.executed[0][1]
    assert first_row[1] == date(2026, 12, 4) and first_row[-1] == 6.5


def test_run_once_replaces_current_state(engine, raw_vehicles):
    kwargs = dict(fetch_weather=lambda lat, lon: WEATHER)
    run.run_once(Settings(), engine, fetch_vehicles=lambda: raw_vehicles, **kwargs)
    run.run_once(Settings(), engine, fetch_vehicles=lambda: raw_vehicles[:1], **kwargs)
    assert count(engine, vehicles_current) == 1  # état courant remplacé
    assert count(engine, snapshot_kpis) == 2     # historique conservé


def test_run_once_without_weather(engine, raw_vehicles):
    def broken(lat, lon):
        raise WeatherAPIError("down")

    summary = run.run_once(Settings(), engine, fetch_vehicles=lambda: raw_vehicles,
                           fetch_weather=broken)
    assert summary["valid"] == 4
    assert count(engine, weather_current) == 0


def test_safe_run_handles_errors(engine):
    def gbfs_down():
        raise GBFSError("down")

    def bug():
        raise ValueError("boom")

    assert run.safe_run(Settings(), engine, fetch_vehicles=gbfs_down) is False
    assert run.safe_run(Settings(), engine, fetch_vehicles=bug) is False
    assert run.safe_run(Settings(), engine, fetch_vehicles=lambda: [],
                        fetch_weather=lambda lat, lon: WEATHER) is True


def test_cassandra_schema_and_empty_snapshot():
    session = FakeSession()
    load_cassandra.ensure_schema(session, "mobility", "dc1", 3)
    assert "'dc1': 3" in session.executed[0][0]
    assert "vehicle_snapshots" in session.executed[1][0]
    import pandas as pd
    assert load_cassandra.write_snapshot(session, "mobility", pd.DataFrame(), SNAPSHOT_TS) == 0


def test_cassandra_chunking(raw_vehicles):
    from data_pipeline.transform import clean_vehicles
    session = FakeSession()
    n = load_cassandra.write_snapshot(session, "ks", clean_vehicles(raw_vehicles),
                                      SNAPSHOT_TS, None, chunk_size=3)
    assert n == 4 and len(session.prepared) == 1


def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("CASSANDRA_HOSTS", "c0, c1,,c2")
    monkeypatch.setenv("CASSANDRA_RF", "3")
    monkeypatch.setenv("CASSANDRA_ENABLED", "False")
    s = Settings()
    assert s.cassandra_hosts == ("c0", "c1", "c2")
    assert s.cassandra_rf == 3 and s.cassandra_enabled is False


@pytest.mark.parametrize("url", ["postgresql+psycopg://u:p@h/db"])
def test_make_engine_postgres_is_lazy(url):
    from common.db import make_engine
    assert make_engine(url).dialect.name == "postgresql"
