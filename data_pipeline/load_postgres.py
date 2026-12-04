"""Chargement dans PostgreSQL : état courant + KPI agrégés + météo."""
from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd
from sqlalchemy import delete, insert
from sqlalchemy.engine import Engine

from common.db import snapshot_kpis, vehicles_current, weather_current


def _records(df: pd.DataFrame, snapshot_ts: datetime) -> list[dict[str, Any]]:
    clean = df.astype(object).where(pd.notna(df), None)
    rows = clean.to_dict(orient="records")
    for row in rows:
        row["snapshot_ts"] = snapshot_ts
    return rows


def load_snapshot(
    engine: Engine,
    df: pd.DataFrame,
    kpis: dict[str, Any],
    weather: dict[str, Any] | None,
    snapshot_ts: datetime,
) -> None:
    """Remplace l'état courant et ajoute une ligne d'historique KPI.

    Tout est fait dans UNE transaction : en cas d'erreur, l'ancien état reste en place.
    """
    with engine.begin() as conn:
        conn.execute(delete(vehicles_current))
        rows = _records(df, snapshot_ts)
        if rows:
            conn.execute(insert(vehicles_current), rows)

        weather = weather or {}
        conn.execute(
            insert(snapshot_kpis),
            [{
                **kpis,
                "snapshot_ts": snapshot_ts,
                "temperature_c": weather.get("temperature_c"),
                "precipitation_mm": weather.get("precipitation_mm"),
            }],
        )
        if weather:
            conn.execute(delete(weather_current))
            conn.execute(
                insert(weather_current),
                [{"id": 1, **weather, "snapshot_ts": snapshot_ts}],
            )
