"""Extraction des données brutes Dott GBFS et Open-Meteo."""
from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, TypeVar

from starter.api.dott_api import GBFSError, get_vehicles
from starter.api.weather_api import WeatherAPIError, get_current_weather

logger = logging.getLogger(__name__)

T = TypeVar("T")

MAX_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 2.0
PARIS_LATITUDE = 48.8566
PARIS_LONGITUDE = 2.3522


@dataclass(frozen=True)
class RawSnapshot:
    """Résultat d'une collecte, avant tout nettoyage."""

    snapshot_at: datetime
    vehicles: list[dict[str, Any]]
    weather: dict[str, Any] | None


def with_retry(
    action: Callable[[], T],
    errors: type[Exception],
    attempts: int = MAX_ATTEMPTS,
    delay: float = RETRY_DELAY_SECONDS,
) -> T:
    """Exécute une action et réessaie avec un délai croissant en cas d'erreur."""
    for attempt in range(1, attempts):
        try:
            return action()
        except errors as exc:
            logger.warning("Tentative %d/%d échouée : %s", attempt, attempts, exc)
            time.sleep(delay * attempt)
    return action()


def extract_snapshot() -> RawSnapshot:
    """Collecte les véhicules et la météo.

    Les véhicules sont indispensables : une erreur Dott est propagée.
    La météo est un enrichissement : son indisponibilité ne bloque pas la collecte.
    """
    snapshot_at = datetime.now(timezone.utc)
    vehicles = with_retry(get_vehicles, GBFSError)

    latitude = float(os.getenv("WEATHER_LATITUDE", PARIS_LATITUDE))
    longitude = float(os.getenv("WEATHER_LONGITUDE", PARIS_LONGITUDE))
    try:
        weather = with_retry(
            lambda: get_current_weather(latitude, longitude), WeatherAPIError
        )
    except WeatherAPIError as exc:
        logger.error("Météo indisponible, collecte poursuivie sans elle : %s", exc)
        weather = None

    return RawSnapshot(snapshot_at=snapshot_at, vehicles=vehicles, weather=weather)
