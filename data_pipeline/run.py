"""Orchestration du pipeline ETL : Extract -> Transform -> Load.

Usage :
    python -m data_pipeline.run          # boucle infinie (toutes les INGEST_INTERVAL_SECONDS)
    python -m data_pipeline.run --once   # une seule collecte (utile pour tester)

Le pipeline expose des métriques Prometheus sur le port 8001 (/metrics).
"""
from __future__ import annotations

import argparse
import logging
import time
from datetime import datetime, timezone
from typing import Any, Callable

from prometheus_client import Counter, Gauge, start_http_server

from common.config import Settings, get_settings
from common.db import init_db, make_engine
from data_pipeline import load_cassandra
from data_pipeline.load_postgres import load_snapshot
from data_pipeline.transform import clean_vehicles, compute_kpis, parse_weather
from starter.api.dott_api import GBFSError, get_vehicles
from starter.api.weather_api import WeatherAPIError, get_current_weather

log = logging.getLogger("pipeline")

RUNS = Counter("pipeline_runs_total", "Collectes exécutées", ["status"])
LAST_SUCCESS = Gauge("pipeline_last_success_timestamp_seconds",
                     "Horodatage de la dernière collecte réussie")
VEHICLES = Gauge("pipeline_vehicles_collected", "Véhicules valides au dernier snapshot")
REJECTED = Gauge("pipeline_vehicles_rejected", "Lignes rejetées au dernier snapshot")


def run_once(
    settings: Settings,
    engine,
    cassandra_session=None,
    fetch_vehicles: Callable[[], list[dict[str, Any]]] = get_vehicles,
    fetch_weather: Callable[..., dict[str, Any]] = get_current_weather,
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> dict[str, Any]:
    """Exécute une collecte complète et retourne un résumé."""
    snapshot_ts = now()

    raw = fetch_vehicles()  # une erreur Dott fait échouer la collecte (pas de données)
    try:
        weather = parse_weather(
            fetch_weather(settings.weather_latitude, settings.weather_longitude)
        )
    except WeatherAPIError as exc:  # la météo est un enrichissement : non bloquant
        log.warning("Météo indisponible, snapshot sans météo : %s", exc)
        weather = None

    df = clean_vehicles(raw)
    kpis = compute_kpis(df)
    load_snapshot(engine, df, kpis, weather, snapshot_ts)

    written = 0
    if cassandra_session is not None:
        written = load_cassandra.write_snapshot(
            cassandra_session, settings.cassandra_keyspace, df, snapshot_ts,
            (weather or {}).get("temperature_c"),
        )

    VEHICLES.set(len(df))
    REJECTED.set(len(raw) - len(df))
    LAST_SUCCESS.set(snapshot_ts.timestamp())
    summary = {"snapshot_ts": snapshot_ts.isoformat(), "raw": len(raw),
               "valid": len(df), "cassandra_rows": written, **kpis}
    log.info("Snapshot OK : %s", summary)
    return summary


def safe_run(settings: Settings, engine, cassandra_session=None, **kwargs) -> bool:
    """Comme run_once mais n'interrompt jamais la boucle : les erreurs sont loguées."""
    try:
        run_once(settings, engine, cassandra_session, **kwargs)
        RUNS.labels(status="success").inc()
        return True
    except (GBFSError, WeatherAPIError) as exc:
        log.error("Source indisponible : %s", exc)
    except Exception:  # noqa: BLE001 - on veut survivre à toute erreur ponctuelle
        log.exception("Erreur inattendue pendant la collecte")
    RUNS.labels(status="error").inc()
    return False


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - point d'entrée
    parser = argparse.ArgumentParser(description="Pipeline ETL mobilité urbaine")
    parser.add_argument("--once", action="store_true", help="une seule collecte")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")

    settings = get_settings()
    engine = make_engine(settings.database_url)
    init_db(engine)

    session = None
    if settings.cassandra_enabled:
        for attempt in range(1, 31):  # Cassandra peut mettre plusieurs minutes à démarrer
            try:
                session = load_cassandra.connect(settings)
                load_cassandra.ensure_schema(session, settings.cassandra_keyspace,
                                             settings.cassandra_dc, settings.cassandra_rf)
                break
            except Exception as exc:  # noqa: BLE001
                log.warning("Cassandra pas prête (essai %s/30) : %s", attempt, exc)
                time.sleep(10)
        else:
            raise SystemExit("Cassandra injoignable")

    if args.once:
        return 0 if safe_run(settings, engine, session) else 1

    start_http_server(8001)
    while True:
        safe_run(settings, engine, session)
        time.sleep(settings.ingest_interval_seconds)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
