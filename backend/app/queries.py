"""Requêtes de lecture sur PostgreSQL, utilisées par l'API."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.engine import Engine

from common.db import snapshot_kpis, vehicles_current, weather_current

BATTERY_BINS = [(0, 10), (10, 20), (20, 30), (30, 40), (40, 50), (50, 60),
                (60, 70), (70, 80), (80, 90), (90, 100.01)]
RANGE_BINS_KM = [(0, 5), (5, 10), (10, 20), (20, 30), (30, 40), (40, 60), (60, 1000)]


@dataclass
class VehicleFilters:
    """Filtres communs à /vehicles, /kpis et /stats/*."""
    min_battery: float | None = None
    max_battery: float | None = None
    min_range_km: float | None = None
    max_range_km: float | None = None
    available: bool | None = None
    vehicle_type: str | None = None
    battery_level: str | None = None

    def clauses(self) -> list[Any]:
        t = vehicles_current.c
        conditions = []
        if self.min_battery is not None:
            conditions.append(t.battery_pct >= self.min_battery)
        if self.max_battery is not None:
            conditions.append(t.battery_pct < self.max_battery)
        if self.min_range_km is not None:
            conditions.append(t.range_km >= self.min_range_km)
        if self.max_range_km is not None:
            conditions.append(t.range_km <= self.max_range_km)
        if self.available is not None:
            conditions.append(t.is_available == self.available)
        if self.vehicle_type:
            conditions.append(t.vehicle_type_id == self.vehicle_type)
        if self.battery_level:
            conditions.append(t.battery_level == self.battery_level)
        return conditions


def _where(filters: VehicleFilters):
    clauses = filters.clauses()
    return and_(*clauses) if clauses else True


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:  # SQLite renvoie des dates naïves
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def ping(engine: Engine) -> bool:
    try:
        with engine.connect() as conn:
            conn.execute(select(1))
        return True
    except Exception:  # noqa: BLE001
        return False


def list_vehicles(engine: Engine, filters: VehicleFilters, limit: int) -> list[dict[str, Any]]:
    stmt = (select(vehicles_current).where(_where(filters))
            .order_by(vehicles_current.c.battery_pct.asc().nulls_last())
            .limit(limit))
    with engine.connect() as conn:
        rows = [dict(r._mapping) for r in conn.execute(stmt)]
    for row in rows:
        row["last_reported"] = _iso(row["last_reported"])
        row["snapshot_ts"] = _iso(row["snapshot_ts"])
    return rows


def last_ingestion(engine: Engine) -> str | None:
    with engine.connect() as conn:
        value = conn.execute(select(func.max(snapshot_kpis.c.snapshot_ts))).scalar()
    return _iso(value)


def kpis(engine: Engine, filters: VehicleFilters, critical: float) -> dict[str, Any]:
    t = vehicles_current.c
    stmt = select(
        func.count().label("total"),
        func.count().filter(t.is_available.is_(True)).label("available"),
        func.count().filter(t.battery_pct < critical).label("critical"),
        func.count().filter(t.is_disabled.is_(True)).label("disabled"),
        func.count().filter(t.is_reserved.is_(True)).label("reserved"),
        func.avg(t.battery_pct).label("avg_battery"),
        func.avg(t.range_km).label("avg_range_km"),
    ).where(_where(filters))
    with engine.connect() as conn:
        row = dict(conn.execute(stmt).one()._mapping)
    for key in ("avg_battery", "avg_range_km"):
        row[key] = None if row[key] is None else round(float(row[key]), 2)
    row["last_ingestion"] = last_ingestion(engine)
    return row


def _histogram(values: list[float], bins: list[tuple[float, float]]) -> list[dict[str, Any]]:
    result = []
    for low, high in bins:
        label = f"{int(low)}-{int(high)}" if high < 1000 else f"{int(low)}+"
        result.append({"bucket": label,
                       "count": sum(1 for v in values if low <= v < high)})
    return result


def _column_values(engine: Engine, column, filters: VehicleFilters) -> list[float]:
    stmt = select(column).where(and_(_where(filters), column.is_not(None)))
    with engine.connect() as conn:
        return [float(v) for v in conn.execute(stmt).scalars()]


def battery_distribution(engine: Engine, filters: VehicleFilters) -> list[dict[str, Any]]:
    return _histogram(_column_values(engine, vehicles_current.c.battery_pct, filters),
                      BATTERY_BINS)


def range_distribution(engine: Engine, filters: VehicleFilters) -> list[dict[str, Any]]:
    return _histogram(_column_values(engine, vehicles_current.c.range_km, filters),
                      RANGE_BINS_KM)


def status_distribution(engine: Engine, filters: VehicleFilters) -> list[dict[str, Any]]:
    t = vehicles_current.c
    stmt = select(t.is_disabled, t.is_reserved, func.count()).where(
        _where(filters)).group_by(t.is_disabled, t.is_reserved)
    counts = {"disponible": 0, "réservé": 0, "désactivé": 0}
    with engine.connect() as conn:
        for disabled, reserved, n in conn.execute(stmt):
            if disabled:
                counts["désactivé"] += n
            elif reserved:
                counts["réservé"] += n
            else:
                counts["disponible"] += n
    return [{"status": k, "count": v} for k, v in counts.items()]


def vehicle_types(engine: Engine) -> list[str]:
    stmt = select(vehicles_current.c.vehicle_type_id).distinct().order_by(
        vehicles_current.c.vehicle_type_id)
    with engine.connect() as conn:
        return [v for v in conn.execute(stmt).scalars() if v]


def history(engine: Engine, hours: int, now: datetime | None = None) -> list[dict[str, Any]]:
    now = now or datetime.now(timezone.utc)
    stmt = (select(snapshot_kpis)
            .where(snapshot_kpis.c.snapshot_ts >= now - timedelta(hours=hours))
            .order_by(snapshot_kpis.c.snapshot_ts))
    with engine.connect() as conn:
        rows = [dict(r._mapping) for r in conn.execute(stmt)]
    for row in rows:
        row["snapshot_ts"] = _iso(row["snapshot_ts"])
    return rows


def weather(engine: Engine) -> dict[str, Any] | None:
    with engine.connect() as conn:
        row = conn.execute(select(weather_current).limit(1)).first()
    if row is None:
        return None
    data = dict(row._mapping)
    data.pop("id", None)
    data["snapshot_ts"] = _iso(data["snapshot_ts"])
    return data
