"""Historisation des snapshots dans Cassandra.

Modèle de données (requête cible : « historique d'un véhicule sur une journée ») :

    vehicle_snapshots
      PRIMARY KEY ((bike_id, day), snapshot_ts)  -- partition = véhicule + jour
      CLUSTERING ORDER BY (snapshot_ts DESC)     -- les plus récents d'abord

La clé de partition (bike_id, day) évite des partitions qui grossissent sans fin.
Le facteur de réplication (RF) vient de CASSANDRA_RF : 1 en local, 3 sur le cluster.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd

CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS {ks}.vehicle_snapshots (
    bike_id text,
    day date,
    snapshot_ts timestamp,
    vehicle_type_id text,
    lat double,
    lon double,
    battery_pct double,
    range_km double,
    is_disabled boolean,
    is_reserved boolean,
    is_available boolean,
    temperature_c double,
    PRIMARY KEY ((bike_id, day), snapshot_ts)
) WITH CLUSTERING ORDER BY (snapshot_ts DESC)
"""

INSERT = """
INSERT INTO {ks}.vehicle_snapshots (bike_id, day, snapshot_ts, vehicle_type_id, lat, lon,
    battery_pct, range_km, is_disabled, is_reserved, is_available, temperature_c)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""


def keyspace_cql(keyspace: str, datacenter: str, rf: int) -> str:
    return (
        f"CREATE KEYSPACE IF NOT EXISTS {keyspace} WITH replication = "
        f"{{'class': 'NetworkTopologyStrategy', '{datacenter}': {rf}}}"
    )


def connect(settings):  # pragma: no cover - nécessite un vrai cluster Cassandra
    """Ouvre une session Cassandra (testé en intégration, pas en unitaire)."""
    from cassandra import ConsistencyLevel
    from cassandra.cluster import Cluster, ExecutionProfile, EXEC_PROFILE_DEFAULT
    from cassandra.policies import DCAwareRoundRobinPolicy

    profile = ExecutionProfile(
        load_balancing_policy=DCAwareRoundRobinPolicy(local_dc=settings.cassandra_dc),
        consistency_level=getattr(ConsistencyLevel, settings.cassandra_consistency),
        request_timeout=30,
    )
    cluster = Cluster(
        list(settings.cassandra_hosts),
        port=settings.cassandra_port,
        execution_profiles={EXEC_PROFILE_DEFAULT: profile},
        protocol_version=5,
    )
    return cluster.connect()


def ensure_schema(session, keyspace: str, datacenter: str, rf: int) -> None:
    session.execute(keyspace_cql(keyspace, datacenter, rf))
    session.execute(CREATE_TABLE.format(ks=keyspace))


def build_rows(df: pd.DataFrame, snapshot_ts: datetime,
               temperature_c: float | None) -> list[tuple[Any, ...]]:
    rows = []
    for rec in df.astype(object).where(pd.notna(df), None).to_dict(orient="records"):
        rows.append((
            rec["bike_id"], snapshot_ts.date(), snapshot_ts, rec["vehicle_type_id"],
            rec["lat"], rec["lon"], rec["battery_pct"], rec["range_km"],
            bool(rec["is_disabled"]), bool(rec["is_reserved"]), bool(rec["is_available"]),
            temperature_c,
        ))
    return rows


def write_snapshot(session, keyspace: str, df: pd.DataFrame, snapshot_ts: datetime,
                   temperature_c: float | None = None, chunk_size: int = 200) -> int:
    """Écrit un snapshot complet ; retourne le nombre de lignes écrites.

    Les écritures sont envoyées en asynchrone par paquets (beaucoup plus rapide
    que des INSERT un par un). Une erreur sur une ligne fait échouer le snapshot.
    """
    if df.empty:
        return 0
    prepared = session.prepare(INSERT.format(ks=keyspace))
    rows = build_rows(df, snapshot_ts, temperature_c)
    for start in range(0, len(rows), chunk_size):
        futures = [session.execute_async(prepared, row)
                   for row in rows[start:start + chunk_size]]
        for future in futures:
            future.result()
    return len(rows)
