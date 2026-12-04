"""Accès à l'API : le dashboard ne lit jamais les bases directement."""
from __future__ import annotations

import os
from datetime import datetime
from typing import Any

import requests

DEFAULT_API_URL = "http://127.0.0.1:8000"
TIMEOUT_SECONDS = 30
PAGE_SIZE = 20_000  # maximum accepté par /api/vehicles


class ApiError(RuntimeError):
    """L'API est injoignable ou a répondu par une erreur."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def api_url() -> str:
    return os.getenv("API_URL", DEFAULT_API_URL).rstrip("/")


def _error_detail(response: requests.Response) -> str:
    try:
        return str(response.json()["detail"])
    except (ValueError, KeyError, TypeError):
        return f"Erreur HTTP {response.status_code}"


def get(path: str, params: dict[str, Any] | None = None) -> Any:
    """Appelle un endpoint et retourne la réponse JSON."""
    try:
        response = requests.get(
            f"{api_url()}{path}", params=params, timeout=TIMEOUT_SECONDS
        )
    except requests.RequestException as exc:
        raise ApiError(f"API injoignable ({api_url()}).") from exc
    if not response.ok:
        raise ApiError(_error_detail(response), response.status_code)
    try:
        return response.json()
    except ValueError as exc:
        raise ApiError("Réponse de l'API illisible.") from exc


def vehicles(filters: dict[str, Any]) -> list[dict]:
    """Récupère tous les véhicules correspondant aux filtres, page par page."""
    items: list[dict] = []
    while True:
        page = get(
            "/api/vehicles", {**filters, "limit": PAGE_SIZE, "offset": len(items)}
        )
        items.extend(page["items"])
        if not page["items"] or len(items) >= page["total"]:
            return items


def kpis(filters: dict[str, Any]) -> dict:
    return get("/api/kpis", filters)


def history(start: datetime, end: datetime) -> list[dict]:
    return get("/api/history", {"start": start.isoformat(), "end": end.isoformat()})


def latest_ingestion() -> dict | None:
    """Retourne None tant qu'aucune collecte n'a été enregistrée."""
    try:
        return get("/api/ingestion/latest")
    except ApiError as exc:
        if exc.status == 404:
            return None
        raise
