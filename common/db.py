"""Schéma PostgreSQL (SQLAlchemy Core), partagé par le pipeline et l'API.

Rôle de PostgreSQL dans le projet :
  * ``vehicles_current`` : l'état courant de chaque véhicule (dernier snapshot) ;
  * ``snapshot_kpis``    : un résumé agrégé par collecte (pour les courbes d'évolution) ;
  * ``weather_current``  : la dernière météo connue.
L'historique détaillé (chaque véhicule à chaque collecte) est stocké dans Cassandra.
"""
from __future__ import annotations

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
)
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

metadata = MetaData()

vehicles_current = Table(
    "vehicles_current",
    metadata,
    Column("bike_id", String(128), primary_key=True),
    Column("vehicle_type_id", String(64)),
    Column("lat", Float, nullable=False),
    Column("lon", Float, nullable=False),
    Column("battery_pct", Float),
    Column("range_km", Float),
    Column("is_disabled", Boolean, nullable=False),
    Column("is_reserved", Boolean, nullable=False),
    Column("is_available", Boolean, nullable=False),
    Column("battery_level", String(16), nullable=False),
    Column("last_reported", DateTime(timezone=True)),
    Column("snapshot_ts", DateTime(timezone=True), nullable=False),
)

snapshot_kpis = Table(
    "snapshot_kpis",
    metadata,
    Column("snapshot_ts", DateTime(timezone=True), primary_key=True),
    Column("total", Integer, nullable=False),
    Column("available", Integer, nullable=False),
    Column("critical", Integer, nullable=False),
    Column("disabled", Integer, nullable=False),
    Column("reserved", Integer, nullable=False),
    Column("avg_battery", Float),
    Column("avg_range_km", Float),
    Column("temperature_c", Float),
    Column("precipitation_mm", Float),
)

weather_current = Table(
    "weather_current",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("observed_at", String(32)),
    Column("temperature_c", Float),
    Column("humidity_pct", Float),
    Column("precipitation_mm", Float),
    Column("wind_kmh", Float),
    Column("snapshot_ts", DateTime(timezone=True), nullable=False),
)


def make_engine(url: str) -> Engine:
    """Crée le moteur SQLAlchemy (SQLite en mémoire accepté pour les tests)."""
    if url.startswith("sqlite"):
        return create_engine(
            url, connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
    return create_engine(url, pool_pre_ping=True)


def init_db(engine: Engine) -> None:
    """Crée les tables si elles n'existent pas (idempotent)."""
    metadata.create_all(engine)
