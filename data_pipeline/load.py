"""Chargement d'un snapshot dans PostgreSQL (état courant) et Cassandra (historique).

Il n'existe aucune réplication entre les deux bases : le pipeline les alimente
successivement et consigne le résultat dans la table « ingestions ».
"""
from __future__ import annotations

import logging
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

import pandas as pd
import psycopg
from cassandra import ConsistencyLevel
from cassandra.cluster import EXEC_PROFILE_DEFAULT, Cluster, ExecutionProfile
from cassandra.concurrent import execute_concurrent_with_args
from cassandra.policies import (
    DCAwareRoundRobinPolicy,
    TokenAwarePolicy,
    WhiteListRoundRobinPolicy,
)
from cassandra.query import UNSET_VALUE
from psycopg.types.json import Jsonb

if TYPE_CHECKING:
    from data_pipeline.run import Snapshot

logger = logging.getLogger(__name__)

WRITE_CONCURRENCY = 50

VEHICLE_COLUMNS = (
    "bike_id", "vehicle_type_id", "latitude", "longitude", "battery_pct",
    "battery_level", "range_km", "is_disabled", "is_reserved", "status",
    "is_available", "last_reported_at", "is_stale", "snapshot_at",
)
WEATHER_COLUMNS = (
    "snapshot_at", "observed_at", "temperature_c", "humidity_pct",
    "precipitation_mm", "wind_speed_kmh",
)
HISTORY_COLUMNS = (
    "bike_id", "day", "snapshot_at", "vehicle_type_id", "latitude",
    "longitude", "battery_pct", "range_km", "status",
)
METRIC_COLUMNS = (
    "day", "snapshot_at", "total_vehicles", "available", "disabled", "reserved",
    "critical_battery", "low_battery", "avg_battery_pct", "avg_range_km",
    "temperature_c",
)


def _native(value: Any) -> Any:
    """Convertit une valeur Pandas/NumPy en type Python ; les manquants en None."""
    if pd.isna(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    return value.item() if hasattr(value, "item") else value


def to_records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    """Transforme le tableau en dictionnaires utilisables par les pilotes."""
    return [
        {column: _native(value) for column, value in row.items()}
        for row in frame.to_dict(orient="records")
    ]


def compute_metrics(snapshot: Snapshot) -> dict[str, Any]:
    """Calcule les indicateurs agrégés de la flotte pour l'historique."""
    vehicles = snapshot.vehicles

    def count(column: str, value: str) -> int:
        return int((vehicles[column] == value).sum())

    def mean(column: str) -> float | None:
        value = vehicles[column].mean()
        return None if pd.isna(value) else round(float(value), 2)

    weather = snapshot.weather or {}
    return {
        "day": snapshot.snapshot_at.date(),
        "snapshot_at": snapshot.snapshot_at,
        "total_vehicles": len(vehicles),
        "available": count("status", "available"),
        "disabled": count("status", "disabled"),
        "reserved": count("status", "reserved"),
        "critical_battery": count("battery_level", "critical"),
        "low_battery": count("battery_level", "low"),
        "avg_battery_pct": mean("battery_pct"),
        "avg_range_km": mean("range_km"),
        "temperature_c": weather.get("temperature_c"),
    }


# --- PostgreSQL --------------------------------------------------------------


def connect_postgres() -> psycopg.Connection:
    return psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
        port=int(os.getenv("POSTGRES_PORT", "5433")),
        dbname=os.getenv("POSTGRES_DB", "mobility"),
        user=os.getenv("POSTGRES_USER", "mobility"),
        password=os.environ["POSTGRES_PASSWORD"],
        connect_timeout=10,
        autocommit=True,
    )


def _insert_statement(table: str, columns: tuple[str, ...]) -> str:
    # Noms de tables et de colonnes constants ; les valeurs sont toujours liées.
    placeholders = ", ".join(["%s"] * len(columns))
    return f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})"


def save_current_state(connection: Any, snapshot: Snapshot) -> None:
    """Remplace l'état courant en une seule transaction."""
    records = to_records(snapshot.vehicles)
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO ingestions (snapshot_at, vehicle_count, quality) "
            "VALUES (%s, %s, %s)",
            (snapshot.snapshot_at, len(records), Jsonb(snapshot.report.as_dict())),
        )
        cursor.execute("DELETE FROM vehicles_current")
        cursor.executemany(
            _insert_statement("vehicles_current", VEHICLE_COLUMNS),
            [[record[column] for column in VEHICLE_COLUMNS] for record in records],
        )
        if snapshot.weather is not None:
            cursor.execute(
                _insert_statement("weather_observations", WEATHER_COLUMNS),
                [snapshot.weather[column] for column in WEATHER_COLUMNS],
            )


def mark_history(
    connection: Any, snapshot: Snapshot, status: str, error: str | None = None
) -> None:
    """Consigne le résultat de l'écriture dans Cassandra."""
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute(
            "UPDATE ingestions SET cassandra_status = %s, error = %s "
            "WHERE snapshot_at = %s",
            (status, error, snapshot.snapshot_at),
        )


# --- Cassandra ---------------------------------------------------------------


def _routing_policy(hosts: list[str]) -> Any:
    """Choisit les nœuds que le pilote a le droit de contacter.

    Hors du réseau Docker, seuls les points de contact sont joignables : le nœud
    contacté coordonne alors les écritures vers les autres réplicas.
    """
    if os.getenv("CASSANDRA_CONTACT_POINTS_ONLY", "false").lower() == "true":
        return WhiteListRoundRobinPolicy(hosts)
    return TokenAwarePolicy(
        DCAwareRoundRobinPolicy(local_dc=os.getenv("CASSANDRA_DC", "dc1"))
    )


@contextmanager
def connect_cassandra() -> Iterator[Any]:
    consistency = os.getenv("CASSANDRA_CONSISTENCY", "QUORUM").upper()
    hosts = os.getenv("CASSANDRA_HOSTS", "127.0.0.1").split(",")
    profile = ExecutionProfile(
        load_balancing_policy=_routing_policy(hosts),
        consistency_level=ConsistencyLevel.name_to_value[consistency],
        request_timeout=30,
    )
    cluster = Cluster(
        contact_points=hosts,
        port=int(os.getenv("CASSANDRA_PORT", "9042")),
        execution_profiles={EXEC_PROFILE_DEFAULT: profile},
        protocol_version=5,
    )
    try:
        yield cluster.connect()
    finally:
        cluster.shutdown()


def _prepare_insert(session: Any, table: str, columns: tuple[str, ...]) -> Any:
    keyspace = os.getenv("CASSANDRA_KEYSPACE", "mobility")
    placeholders = ", ".join(["?"] * len(columns))
    return session.prepare(
        f"INSERT INTO {keyspace}.{table} ({', '.join(columns)}) "
        f"VALUES ({placeholders})"
    )


def _parameters(record: dict[str, Any], columns: tuple[str, ...]) -> list[Any]:
    # UNSET évite de créer une « tombstone » Cassandra pour une valeur absente.
    return [UNSET_VALUE if record[c] is None else record[c] for c in columns]


def save_history(session: Any, snapshot: Snapshot) -> None:
    """Historise les véhicules, puis les agrégats.

    Les agrégats sont écrits en dernier : leur présence signale un snapshot complet.
    """
    day = snapshot.snapshot_at.date()
    history = [
        _parameters({**record, "day": day}, HISTORY_COLUMNS)
        for record in to_records(snapshot.vehicles)
    ]
    execute_concurrent_with_args(
        session,
        _prepare_insert(session, "vehicle_history", HISTORY_COLUMNS),
        history,
        concurrency=WRITE_CONCURRENCY,
    )
    session.execute(
        _prepare_insert(session, "snapshot_metrics", METRIC_COLUMNS),
        _parameters(compute_metrics(snapshot), METRIC_COLUMNS),
    )


# --- Orchestration -----------------------------------------------------------


def load_snapshot(
    snapshot: Snapshot,
    postgres: Callable[[], Any] = connect_postgres,
    cassandra: Callable[[], Any] = connect_cassandra,
) -> None:
    """Charge un snapshot dans les deux bases."""
    with postgres() as connection:
        save_current_state(connection, snapshot)
        try:
            with cassandra() as session:
                save_history(session, snapshot)
        except Exception as exc:
            mark_history(connection, snapshot, "failed", str(exc)[:500])
            raise
        mark_history(connection, snapshot, "success")
    logger.info("Snapshot chargé : %d véhicules", len(snapshot.vehicles))
