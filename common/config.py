"""Configuration centralisée, lue depuis les variables d'environnement.

Aucune valeur secrète n'est écrite ici : les mots de passe arrivent par
l'environnement (fichier .env en local, Secret Kubernetes en production).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str) -> str:
    return os.getenv(name, default)


@dataclass(frozen=True)
class Settings:
    database_url: str = field(
        default_factory=lambda: _env(
            "DATABASE_URL", "postgresql+psycopg://mobility:mobility@localhost:5432/mobility"
        )
    )
    cassandra_hosts: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            h.strip() for h in _env("CASSANDRA_HOSTS", "localhost").split(",") if h.strip()
        )
    )
    cassandra_port: int = field(default_factory=lambda: int(_env("CASSANDRA_PORT", "9042")))
    cassandra_keyspace: str = field(default_factory=lambda: _env("CASSANDRA_KEYSPACE", "mobility"))
    cassandra_dc: str = field(default_factory=lambda: _env("CASSANDRA_DC", "dc1"))
    cassandra_rf: int = field(default_factory=lambda: int(_env("CASSANDRA_RF", "1")))
    cassandra_consistency: str = field(
        default_factory=lambda: _env("CASSANDRA_CONSISTENCY", "LOCAL_QUORUM")
    )
    cassandra_enabled: bool = field(
        default_factory=lambda: _env("CASSANDRA_ENABLED", "true").lower() == "true"
    )
    weather_latitude: float = field(
        default_factory=lambda: float(_env("WEATHER_LATITUDE", "48.8566"))
    )
    weather_longitude: float = field(
        default_factory=lambda: float(_env("WEATHER_LONGITUDE", "2.3522"))
    )
    ingest_interval_seconds: int = field(
        default_factory=lambda: int(_env("INGEST_INTERVAL_SECONDS", "300"))
    )
    critical_battery_threshold: float = 20.0


def get_settings() -> Settings:
    return Settings()
