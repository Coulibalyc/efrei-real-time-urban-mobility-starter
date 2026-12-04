"""API REST FastAPI — Real-Time Urban Mobility Intelligence.

Documentation interactive : http://<hôte>:8000/docs
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import CONTENT_TYPE_LATEST, Gauge, generate_latest
from sqlalchemy.engine import Engine

from backend.app import queries
from backend.app.metrics import metrics_middleware
from backend.app.queries import VehicleFilters
from common.config import get_settings
from common.db import init_db, make_engine

log = logging.getLogger("api")

LAST_INGESTION_AGE = Gauge("mobility_last_ingestion_age_seconds",
                           "Âge (s) du dernier snapshot en base (-1 si aucun)")


def create_app(engine: Engine | None = None) -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:  # crée les tables si l'API démarre avant la 1re collecte
            init_db(app.state.engine)
        except Exception as exc:  # noqa: BLE001 - la base peut démarrer après l'API
            log.warning("Initialisation du schéma impossible : %s", exc)
        yield

    app = FastAPI(
        lifespan=lifespan,
        title="Urban Mobility API",
        version="1.0.0",
        description="KPI, statistiques et positions des véhicules Dott à Paris.",
    )
    app.state.engine = engine or make_engine(settings.database_url)
    app.state.critical = settings.critical_battery_threshold
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"],
                       allow_headers=["*"])
    app.middleware("http")(metrics_middleware)

    def get_engine(request: Request) -> Engine:
        return request.app.state.engine

    def get_filters(
        min_battery: float | None = Query(None, ge=0, le=100, description="Batterie min (%)"),
        max_battery: float | None = Query(None, ge=0, le=100,
                                          description="Batterie max exclue (%) ex. 20"),
        min_range_km: float | None = Query(None, ge=0),
        max_range_km: float | None = Query(None, ge=0),
        available: bool | None = Query(None, description="Disponible (non désactivé/réservé)"),
        vehicle_type: str | None = Query(None),
        battery_level: Literal["critical", "low", "ok", "unknown"] | None = Query(None),
    ) -> VehicleFilters:
        if (min_battery is not None and max_battery is not None
                and min_battery > max_battery):
            raise HTTPException(422, "min_battery doit être <= max_battery")
        return VehicleFilters(min_battery, max_battery, min_range_km, max_range_km,
                              available, vehicle_type, battery_level)

    @app.get("/api/health", tags=["santé"])
    def health(response: Response, engine: Engine = Depends(get_engine)):
        ok = queries.ping(engine)
        if not ok:
            response.status_code = 503
        return {"status": "ok" if ok else "degraded",
                "database": "ok" if ok else "unreachable"}

    @app.get("/api/vehicles", tags=["véhicules"])
    def vehicles(filters: VehicleFilters = Depends(get_filters),
                 limit: int = Query(5000, ge=1, le=20000),
                 engine: Engine = Depends(get_engine)):
        items = queries.list_vehicles(engine, filters, limit)
        return {"count": len(items), "items": items}

    @app.get("/api/kpis", tags=["indicateurs"])
    def kpis(filters: VehicleFilters = Depends(get_filters),
             engine: Engine = Depends(get_engine)):
        return queries.kpis(engine, filters, app.state.critical)

    @app.get("/api/stats/battery-distribution", tags=["statistiques"])
    def battery_distribution(filters: VehicleFilters = Depends(get_filters),
                             engine: Engine = Depends(get_engine)):
        return queries.battery_distribution(engine, filters)

    @app.get("/api/stats/range-distribution", tags=["statistiques"])
    def range_distribution(filters: VehicleFilters = Depends(get_filters),
                           engine: Engine = Depends(get_engine)):
        return queries.range_distribution(engine, filters)

    @app.get("/api/stats/status", tags=["statistiques"])
    def status(filters: VehicleFilters = Depends(get_filters),
               engine: Engine = Depends(get_engine)):
        return queries.status_distribution(engine, filters)

    @app.get("/api/history", tags=["statistiques"])
    def history(hours: int = Query(24, ge=1, le=24 * 30),
                engine: Engine = Depends(get_engine)):
        return queries.history(engine, hours)

    @app.get("/api/vehicle-types", tags=["véhicules"])
    def vehicle_types(engine: Engine = Depends(get_engine)):
        return queries.vehicle_types(engine)

    @app.get("/api/weather", tags=["météo"])
    def weather(engine: Engine = Depends(get_engine)):
        data = queries.weather(engine)
        if data is None:
            raise HTTPException(404, "Aucune donnée météo ingérée pour l'instant")
        return data

    @app.get("/metrics", include_in_schema=False)
    def metrics(engine: Engine = Depends(get_engine)):
        try:
            last = queries.last_ingestion(engine)
        except Exception:  # noqa: BLE001 - la base peut être indisponible
            last = None
        if last:
            age = datetime.now(timezone.utc) - datetime.fromisoformat(last)
            LAST_INGESTION_AGE.set(age.total_seconds())
        else:
            LAST_INGESTION_AGE.set(-1)
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app


app = create_app()
