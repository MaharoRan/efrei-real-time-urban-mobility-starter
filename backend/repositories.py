"""Lecture des données dans PostgreSQL (état courant) et Cassandra (historique)."""
from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from typing import Any

import psycopg
from psycopg.rows import dict_row

from backend.schemas import VehicleFilters, VehicleQuery
from data_pipeline.load import (
    METRIC_COLUMNS,
    VEHICLE_COLUMNS,
    connect_cassandra,
    connect_postgres,
)

logger = logging.getLogger(__name__)


class StorageUnavailable(RuntimeError):
    """Une base de données ne répond pas."""


# Filtre -> condition SQL. Les valeurs sont toujours liées, jamais concaténées.
CONDITIONS = {
    "min_battery": "battery_pct >= %s",
    "battery_below": "battery_pct < %s",
    "min_range_km": "range_km >= %s",
    "max_range_km": "range_km <= %s",
    "available": "is_available = %s",
    "status": "status = %s",
    "battery_level": "battery_level = %s",
    "vehicle_type": "vehicle_type_id = %s",
}

KPI_SELECT = """
SELECT count(*) AS total_vehicles,
       count(*) FILTER (WHERE status = 'available') AS available,
       count(*) FILTER (WHERE status = 'disabled') AS disabled,
       count(*) FILTER (WHERE status = 'reserved') AS reserved,
       count(*) FILTER (WHERE battery_level = 'critical') AS critical_battery,
       count(*) FILTER (WHERE battery_level = 'low') AS low_battery,
       round(avg(battery_pct)::numeric, 2)::float AS avg_battery_pct,
       round(avg(range_km)::numeric, 2)::float AS avg_range_km,
       (SELECT max(snapshot_at) FROM ingestions) AS last_ingestion_at
FROM vehicles_current
"""


def build_where(filters: VehicleFilters) -> tuple[str, list[Any]]:
    """Construit la clause WHERE correspondant aux filtres renseignés."""
    values = filters.model_dump(include=set(CONDITIONS), exclude_none=True)
    if not values:
        return "", []
    clause = " AND ".join(CONDITIONS[name] for name in values)
    return f" WHERE {clause}", list(values.values())


class PostgresRepository:
    """Requêtes sur l'état courant de la flotte."""

    def __init__(self, connect: Callable[[], Any] = connect_postgres) -> None:
        self._connect = connect

    def _query(self, query: str, parameters: list[Any] | None = None) -> list[dict]:
        try:
            with self._connect() as connection:
                with connection.cursor(row_factory=dict_row) as cursor:
                    cursor.execute(query, parameters or [])
                    return cursor.fetchall()
        except (psycopg.Error, KeyError) as exc:
            # KeyError : mot de passe absent de l'environnement.
            logger.error("PostgreSQL indisponible : %s", exc)
            raise StorageUnavailable("PostgreSQL est indisponible.") from exc

    def ping(self) -> None:
        self._query("SELECT 1")

    def vehicles(self, query: VehicleQuery) -> tuple[int, list[dict]]:
        where, values = build_where(query)
        total = self._query(f"SELECT count(*) AS n FROM vehicles_current{where}", values)
        rows = self._query(
            f"SELECT {', '.join(VEHICLE_COLUMNS)} FROM vehicles_current{where} "
            "ORDER BY bike_id LIMIT %s OFFSET %s",
            [*values, query.limit, query.offset],
        )
        return total[0]["n"], rows

    def kpis(self, filters: VehicleFilters) -> dict:
        where, values = build_where(filters)
        return self._query(KPI_SELECT + where, values)[0]

    def latest_ingestion(self) -> dict | None:
        rows = self._query(
            "SELECT snapshot_at, vehicle_count, quality, cassandra_status, recorded_at "
            "FROM ingestions ORDER BY snapshot_at DESC LIMIT 1"
        )
        return rows[0] if rows else None


def _as_utc(row: dict) -> dict:
    # Le pilote Cassandra renvoie des dates UTC sans fuseau.
    row["snapshot_at"] = row["snapshot_at"].replace(tzinfo=timezone.utc)
    return row


def days_between(start: datetime, end: datetime) -> list[date]:
    """Liste les partitions journalières (UTC) couvrant la période."""
    first = start.astimezone(timezone.utc).date()
    last = end.astimezone(timezone.utc).date()
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


class CassandraRepository:
    """Requêtes sur l'historique. La session est ouverte une fois puis réutilisée."""

    def __init__(self, connect: Callable[[], Any] = connect_cassandra) -> None:
        self._connect = connect
        self._context: Any = None
        self._session: Any = None
        self._lock = threading.Lock()

    def _get_session(self) -> Any:
        with self._lock:
            if self._session is None:
                context = self._connect()
                self._session = context.__enter__()
                self._context = context
            return self._session

    def _execute(self, query: str, parameters: tuple = ()) -> list[dict]:
        try:
            rows = self._get_session().execute(query, parameters)
            return [row._asdict() for row in rows]
        except Exception as exc:  # le pilote lève des types d'erreurs très variés
            logger.error("Cassandra indisponible : %s", exc)
            raise StorageUnavailable("Cassandra est indisponible.") from exc

    @staticmethod
    def _table(name: str) -> str:
        return f"{os.getenv('CASSANDRA_KEYSPACE', 'mobility')}.{name}"

    def ping(self) -> None:
        self._execute("SELECT release_version FROM system.local")

    def history(self, start: datetime, end: datetime) -> list[dict]:
        """Indicateurs de la flotte entre deux instants, par ordre chronologique."""
        columns = ", ".join(c for c in METRIC_COLUMNS if c != "day")
        query = (
            f"SELECT {columns} FROM {self._table('snapshot_metrics')} "
            "WHERE day = %s AND snapshot_at >= %s AND snapshot_at <= %s"
        )
        rows = [
            _as_utc(row)
            for day in days_between(start, end)
            for row in self._execute(query, (day, start, end))
        ]
        return sorted(rows, key=lambda row: row["snapshot_at"])

    def close(self) -> None:
        with self._lock:
            if self._context is not None:
                self._context.__exit__(None, None, None)
            self._context = self._session = None
