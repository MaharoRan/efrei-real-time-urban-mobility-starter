"""Métriques techniques de l'API, au format Prometheus."""
from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

from backend.repositories import StorageUnavailable

REQUESTS = Counter("http_requests_total", "Requêtes HTTP traitées.", ["method", "path", "status"])
DURATION = Histogram("http_request_duration_seconds", "Durée des requêtes HTTP.", ["path"])
DEPENDENCY_UP = Gauge("mobility_dependency_up", "1 si la base répond à l'API.", ["dependency"])
LAST_SNAPSHOT = Gauge(
    "mobility_last_ingestion_timestamp_seconds", "Instant du dernier snapshot ingéré."
)
LAST_VEHICLES = Gauge("mobility_last_ingestion_vehicles", "Véhicules du dernier snapshot.")
LAST_CASSANDRA = Gauge(
    "mobility_last_ingestion_cassandra_success",
    "1 si le dernier snapshot a été historisé dans Cassandra.",
)


async def record_request(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Compte chaque requête et mesure sa durée."""
    start = time.perf_counter()
    status = 500  # conservé si le traitement lève une exception
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        # Le gabarit de route évite une série par URL inconnue.
        path = getattr(request.scope.get("route"), "path", "unmatched")
        if path != "/metrics":
            REQUESTS.labels(request.method, path, status).inc()
            DURATION.labels(path).observe(time.perf_counter() - start)


def _is_up(repository: Any) -> bool:
    try:
        repository.ping()
    except StorageUnavailable:
        return False
    return True


def render(postgres: Any, cassandra: Any) -> Response:
    """Actualise l'état des bases et du pipeline, puis produit l'exposition."""
    DEPENDENCY_UP.labels("postgres").set(_is_up(postgres))
    DEPENDENCY_UP.labels("cassandra").set(_is_up(cassandra))
    try:
        ingestion = postgres.latest_ingestion()
    except StorageUnavailable:
        ingestion = None  # les dernières valeurs connues restent exposées
    if ingestion:
        LAST_SNAPSHOT.set(ingestion["snapshot_at"].timestamp())
        LAST_VEHICLES.set(ingestion["vehicle_count"])
        LAST_CASSANDRA.set(ingestion["cassandra_status"] == "success")
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
