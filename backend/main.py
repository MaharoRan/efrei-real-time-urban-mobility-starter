"""Point d'entrée de l'API.

    uvicorn backend.main:app --reload --port 8000

Documentation interactive : http://localhost:8000/docs
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse

from backend import metrics
from backend.repositories import (
    CassandraRepository,
    PostgresRepository,
    StorageUnavailable,
)
from backend.schemas import (
    Health,
    HistoryPoint,
    Ingestion,
    Kpis,
    VehicleFilters,
    VehicleList,
    VehicleQuery,
)

DEFAULT_PERIOD = timedelta(hours=24)
MAX_PERIOD = timedelta(days=31)

postgres_repository = PostgresRepository()
cassandra_repository = CassandraRepository()


def get_postgres() -> PostgresRepository:
    return postgres_repository


def get_cassandra() -> CassandraRepository:
    return cassandra_repository


Postgres = Annotated[PostgresRepository, Depends(get_postgres)]
Cassandra = Annotated[CassandraRepository, Depends(get_cassandra)]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    load_dotenv()
    yield
    cassandra_repository.close()


app = FastAPI(
    title="Urban Mobility Intelligence API",
    description="Supervision de la flotte Dott à Paris. « Disponible » signifie "
    "ni désactivé ni réservé : ce n'est pas une garantie commerciale.",
    version="1.0.0",
    lifespan=lifespan,
)
app.middleware("http")(metrics.record_request)


@app.exception_handler(StorageUnavailable)
def storage_unavailable(request: Request, exc: StorageUnavailable) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": str(exc)})


def _is_up(repository: Any) -> bool:
    try:
        repository.ping()
    except StorageUnavailable:
        return False
    return True


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    """Docker Desktop ouvre la racine : on la renvoie vers la documentation."""
    return RedirectResponse("/docs")


@app.get("/api/health", tags=["santé"])
def health(response: Response, postgres: Postgres, cassandra: Cassandra) -> Health:
    """État des bases (sonde de disponibilité).

    Sans PostgreSQL le service répond 503 ; sans Cassandra seul l'historique manque.
    """
    postgres_up, cassandra_up = _is_up(postgres), _is_up(cassandra)
    if not postgres_up:
        response.status_code = 503
        status = "unavailable"
    else:
        status = "ok" if cassandra_up else "degraded"
    return Health(status=status, postgres=postgres_up, cassandra=cassandra_up)


@app.get("/metrics", include_in_schema=False)
def prometheus_metrics(postgres: Postgres, cassandra: Cassandra) -> Response:
    return metrics.render(postgres, cassandra)


@app.get("/api/vehicles", response_model=VehicleList, tags=["véhicules"])
def list_vehicles(query: Annotated[VehicleQuery, Query()], postgres: Postgres) -> Any:
    total, items = postgres.vehicles(query)
    return {"total": total, "items": items}


@app.get("/api/kpis", response_model=Kpis, tags=["indicateurs"])
def get_kpis(filters: Annotated[VehicleFilters, Query()], postgres: Postgres) -> Any:
    return postgres.kpis(filters)


def _to_utc(value: datetime) -> datetime:
    """Une date sans fuseau est considérée comme étant en UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


@app.get(
    "/api/history",
    response_model=list[HistoryPoint],
    tags=["historique"],
    responses={422: {"description": "Période invalide"}},
)
def get_history(
    cassandra: Cassandra,
    start: datetime | None = None,
    end: datetime | None = None,
) -> Any:
    """Évolution de la flotte (24 dernières heures par défaut, 31 jours au plus)."""
    end = _to_utc(end) if end else datetime.now(timezone.utc)
    start = _to_utc(start) if start else end - DEFAULT_PERIOD
    if start > end:
        raise HTTPException(422, "start doit précéder end.")
    if end - start > MAX_PERIOD:
        raise HTTPException(422, "La période ne peut pas dépasser 31 jours.")
    return cassandra.history(start, end)


@app.get(
    "/api/ingestion/latest",
    response_model=Ingestion,
    tags=["pipeline"],
    responses={404: {"description": "Aucune ingestion enregistrée"}},
)
def get_latest_ingestion(postgres: Postgres) -> Any:
    ingestion = postgres.latest_ingestion()
    if ingestion is None:
        raise HTTPException(404, "Aucune ingestion enregistrée.")
    return ingestion
