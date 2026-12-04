"""Transformations ETL : nettoyage, validation et normalisation.

Règles documentées (voir docs/ETL.md) :
  * batterie : ``current_fuel_percent`` (0-1 en GBFS) -> pourcentage 0-100 ;
    une valeur déjà entre 1 et 100 est conservée telle quelle, sinon -> NaN ;
  * autonomie : ``current_range_meters`` -> kilomètres ; valeur négative -> NaN ;
  * coordonnées : on garde uniquement les points dans une zone autour de Paris ;
  * doublons : un seul enregistrement par ``bike_id`` (le plus récent) ;
  * disponibilité (règle simplifiée, PAS une garantie commerciale) :
    ``disponible = non désactivé ET non réservé``.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pandas as pd

# Zone large autour de Paris / petite couronne (filtre des coordonnées aberrantes)
LAT_MIN, LAT_MAX = 48.6, 49.1
LON_MIN, LON_MAX = 1.9, 2.8

CRITICAL_THRESHOLD = 20.0
LOW_THRESHOLD = 40.0

VEHICLE_COLUMNS = [
    "bike_id",
    "vehicle_type_id",
    "lat",
    "lon",
    "battery_pct",
    "range_km",
    "is_disabled",
    "is_reserved",
    "is_available",
    "battery_level",
    "last_reported",
]


def normalize_battery(value: Any) -> float | None:
    """Convertit la charge en pourcentage (0-100) ou renvoie None si invalide."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if pd.isna(v) or v < 0:
        return None
    if v <= 1:
        return round(v * 100, 1)
    if v <= 100:
        return round(v, 1)
    return None


def normalize_range_km(value: Any) -> float | None:
    """Convertit une autonomie en mètres vers des kilomètres."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if pd.isna(v) or v < 0:
        return None
    return round(v / 1000, 2)


def battery_level(pct: float | None) -> str:
    """Classe de batterie utilisée par le dashboard (couleurs rouge/orange/vert)."""
    if pct is None or pd.isna(pct):
        return "unknown"
    if pct < CRITICAL_THRESHOLD:
        return "critical"
    if pct < LOW_THRESHOLD:
        return "low"
    return "ok"


def _to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not pd.isna(value):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes"}
    return False


def _to_datetime(value: Any) -> datetime | None:
    """GBFS v2 : timestamp POSIX en secondes. Accepte aussi une chaîne ISO."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        parsed = datetime.fromisoformat(str(value))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def clean_vehicles(raw: list[dict[str, Any]]) -> pd.DataFrame:
    """Transforme la liste brute GBFS en DataFrame propre et normalisé."""
    if not raw:
        return pd.DataFrame(columns=VEHICLE_COLUMNS)

    df = pd.DataFrame(raw)
    for col in ("bike_id", "vehicle_type_id", "lat", "lon", "current_fuel_percent",
                "current_range_meters", "is_disabled", "is_reserved", "last_reported"):
        if col not in df.columns:
            df[col] = None

    # 1. identifiant et coordonnées obligatoires
    df = df[df["bike_id"].notna() & (df["bike_id"].astype(str).str.strip() != "")]
    df = df.assign(
        bike_id=df["bike_id"].astype(str).str.strip(),
        lat=pd.to_numeric(df["lat"], errors="coerce"),
        lon=pd.to_numeric(df["lon"], errors="coerce"),
    )
    df = df[df["lat"].between(LAT_MIN, LAT_MAX) & df["lon"].between(LON_MIN, LON_MAX)]

    # 2. normalisation des unités et des types
    df = df.assign(
        battery_pct=df["current_fuel_percent"].map(normalize_battery),
        range_km=df["current_range_meters"].map(normalize_range_km),
        is_disabled=df["is_disabled"].map(_to_bool),
        is_reserved=df["is_reserved"].map(_to_bool),
        last_reported=df["last_reported"].map(_to_datetime),
        vehicle_type_id=df["vehicle_type_id"].fillna("unknown").astype(str),
    )

    # 3. doublons : on garde la remontée la plus récente par véhicule
    df = df.sort_values("last_reported", na_position="first").drop_duplicates(
        "bike_id", keep="last"
    )

    # 4. règles métier
    df = df.assign(
        is_available=~df["is_disabled"] & ~df["is_reserved"],
        battery_level=df["battery_pct"].map(battery_level),
    )
    df["battery_pct"] = df["battery_pct"].astype("float64")
    df["range_km"] = df["range_km"].astype("float64")
    return df[VEHICLE_COLUMNS].reset_index(drop=True)


def parse_weather(payload: dict[str, Any]) -> dict[str, Any]:
    """Extrait les champs utiles de la réponse Open-Meteo."""
    current = payload.get("current") or {}

    def num(key: str) -> float | None:
        try:
            return float(current[key])
        except (KeyError, TypeError, ValueError):
            return None

    return {
        "observed_at": current.get("time"),
        "temperature_c": num("temperature_2m"),
        "humidity_pct": num("relative_humidity_2m"),
        "precipitation_mm": num("precipitation"),
        "wind_kmh": num("wind_speed_10m"),
    }


def _mean(series: pd.Series) -> float | None:
    value = series.mean()
    return None if pd.isna(value) else round(float(value), 2)


def compute_kpis(df: pd.DataFrame) -> dict[str, Any]:
    """Calcule les KPI d'un snapshot (utilisés par l'API et l'historique)."""
    if df.empty:
        return {"total": 0, "available": 0, "critical": 0, "disabled": 0,
                "reserved": 0, "avg_battery": None, "avg_range_km": None}
    return {
        "total": int(len(df)),
        "available": int(df["is_available"].sum()),
        "critical": int((df["battery_pct"] < CRITICAL_THRESHOLD).sum()),
        "disabled": int(df["is_disabled"].sum()),
        "reserved": int(df["is_reserved"].sum()),
        "avg_battery": _mean(df["battery_pct"]),
        "avg_range_km": _mean(df["range_km"]),
    }
