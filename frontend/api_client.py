"""Client HTTP du dashboard vers l'API FastAPI + petites fonctions d'affichage.

Ces fonctions sont séparées de app.py pour pouvoir être testées unitairement.
"""
from __future__ import annotations

import os
from typing import Any

import requests

API_URL = os.getenv("API_URL", "http://localhost:8000")

BATTERY_COLORS = {"critical": "#d62728", "low": "#ff7f0e", "ok": "#2ca02c",
                  "unknown": "#7f7f7f"}
BATTERY_LABELS = {"critical": "Critique (< 20 %)", "low": "Faible (20-40 %)",
                  "ok": "Correct (≥ 40 %)", "unknown": "Inconnue"}


class APIError(RuntimeError):
    """L'API est injoignable ou a renvoyé une erreur."""


def build_params(min_battery: float = 0, max_battery: float = 100,
                 min_range_km: float | None = None, max_range_km: float | None = None,
                 availability: str = "tous", vehicle_type: str = "tous") -> dict[str, Any]:
    """Convertit les valeurs des widgets en paramètres de requête pour l'API."""
    params: dict[str, Any] = {}
    if min_battery > 0:
        params["min_battery"] = min_battery
    if max_battery < 100:
        params["max_battery"] = max_battery
    if min_range_km:
        params["min_range_km"] = min_range_km
    if max_range_km is not None:
        params["max_range_km"] = max_range_km
    if availability == "disponibles":
        params["available"] = "true"
    elif availability == "indisponibles":
        params["available"] = "false"
    if vehicle_type and vehicle_type != "tous":
        params["vehicle_type"] = vehicle_type
    return params


def get(path: str, params: dict[str, Any] | None = None, base_url: str | None = None,
        timeout: int = 15) -> Any:
    url = f"{(base_url or API_URL).rstrip('/')}{path}"
    try:
        response = requests.get(url, params=params, timeout=timeout)
        response.raise_for_status()
        return response.json()
    except requests.RequestException as exc:
        raise APIError(f"Appel API impossible ({url}) : {exc}") from exc


def battery_color(level: str | None) -> str:
    return BATTERY_COLORS.get(level or "unknown", BATTERY_COLORS["unknown"])


def popup_html(vehicle: dict[str, Any]) -> str:
    """Fiche de détail affichée au clic sur un véhicule de la carte."""
    def fmt(value: Any, suffix: str = "") -> str:
        return "n/d" if value is None else f"{value}{suffix}"

    status = ("désactivé" if vehicle.get("is_disabled")
              else "réservé" if vehicle.get("is_reserved") else "disponible")
    return (
        f"<b>{vehicle.get('bike_id')}</b><br>"
        f"Type : {fmt(vehicle.get('vehicle_type_id'))}<br>"
        f"Batterie : {fmt(vehicle.get('battery_pct'), ' %')}<br>"
        f"Autonomie : {fmt(vehicle.get('range_km'), ' km')}<br>"
        f"Statut : {status}<br>"
        f"Dernière remontée : {fmt(vehicle.get('last_reported'))}"
    )
