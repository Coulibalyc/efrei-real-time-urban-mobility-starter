"""Fixtures partagées : base SQLite en mémoire + données de test contrôlées."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from common.db import init_db, make_engine

SNAPSHOT_TS = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def engine():
    eng = make_engine("sqlite://")
    init_db(eng)
    return eng


@pytest.fixture
def raw_vehicles():
    """Échantillon fictif couvrant les cas limites (doublon, nulls, hors zone…)."""
    return [
        {"bike_id": "a", "vehicle_type_id": "dott_ebike", "lat": 48.85, "lon": 2.35,
         "current_fuel_percent": 0.15, "current_range_meters": 9000,
         "is_disabled": False, "is_reserved": False, "last_reported": 1796126400},
        {"bike_id": "b", "vehicle_type_id": "dott_ebike", "lat": 48.86, "lon": 2.36,
         "current_fuel_percent": 0.35, "current_range_meters": 21000,
         "is_disabled": 0, "is_reserved": 1, "last_reported": 1796126400},
        {"bike_id": "c", "vehicle_type_id": "dott_scooter", "lat": 48.87, "lon": 2.30,
         "current_fuel_percent": 0.90, "current_range_meters": 55000,
         "is_disabled": True, "is_reserved": False, "last_reported": 1796126400},
        # doublon de "a" plus récent -> doit remplacer la première ligne
        {"bike_id": "a", "vehicle_type_id": "dott_ebike", "lat": 48.851, "lon": 2.351,
         "current_fuel_percent": 0.12, "current_range_meters": 8000,
         "is_disabled": False, "is_reserved": False, "last_reported": 1796126500},
        # batterie manquante, type manquant
        {"bike_id": "d", "lat": 48.80, "lon": 2.40, "current_fuel_percent": None,
         "is_disabled": "false", "is_reserved": "false"},
        # invalides : hors zone, sans id, coordonnées non numériques
        {"bike_id": "x", "lat": 40.0, "lon": -3.0, "current_fuel_percent": 0.5},
        {"bike_id": None, "lat": 48.85, "lon": 2.35},
        {"bike_id": "y", "lat": "abc", "lon": 2.35},
    ]
