"""Nettoyage, validation et normalisation des données collectées."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import pandas as pd

# Zone géographique acceptée : Paris et sa proche banlieue.
LATITUDE_BOUNDS = (48.75, 48.99)
LONGITUDE_BOUNDS = (2.15, 2.55)

# Autonomie maximale déclarée par Dott dans le flux vehicle_types.
MAX_RANGE_METERS = 100_000

CRITICAL_BATTERY_PCT = 20
LOW_BATTERY_PCT = 40

STALE_AFTER = timedelta(hours=1)
CLOCK_TOLERANCE = timedelta(minutes=5)

SOURCE_COLUMNS = [
    "bike_id",
    "vehicle_type_id",
    "lat",
    "lon",
    "current_fuel_percent",
    "current_range_meters",
    "is_disabled",
    "is_reserved",
    "last_reported",
]

OUTPUT_COLUMNS = [
    "snapshot_at",
    "bike_id",
    "vehicle_type_id",
    "latitude",
    "longitude",
    "battery_pct",
    "battery_level",
    "range_km",
    "is_disabled",
    "is_reserved",
    "status",
    "is_available",
    "last_reported_at",
    "is_stale",
]

# Colonne produite -> (champ Open-Meteo, minimum, maximum)
WEATHER_FIELDS = {
    "temperature_c": ("temperature_2m", -40, 55),
    "humidity_pct": ("relative_humidity_2m", 0, 100),
    "precipitation_mm": ("precipitation", 0, 500),
    "wind_speed_kmh": ("wind_speed_10m", 0, 300),
}


@dataclass
class QualityReport:
    """Compteurs de qualité d'une transformation."""

    received: int = 0
    kept: int = 0
    rejected_missing_id: int = 0
    rejected_coordinates: int = 0
    removed_duplicates: int = 0
    invalid_battery: int = 0
    invalid_range: int = 0
    unknown_status: int = 0
    stale: int = 0

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


def _bounded_numbers(series: pd.Series, minimum: float, maximum: float) -> pd.Series:
    """Convertit en nombres ; les valeurs illisibles ou hors bornes deviennent nulles."""
    values = series.map(lambda v: None if isinstance(v, bool) else v)
    numbers = pd.to_numeric(values, errors="coerce").astype("float64")
    return numbers.where(numbers.between(minimum, maximum))


def _to_bool(value: Any) -> bool | None:
    """Accepte les booléens et 0/1 ; toute autre valeur est inconnue."""
    if pd.api.types.is_scalar(value) and not isinstance(value, str) and value in (0, 1):
        return bool(value)
    return None


def battery_level(battery_pct: float | None) -> str:
    """Classe un niveau de batterie exprimé en pourcentage."""
    if battery_pct is None or pd.isna(battery_pct):
        return "unknown"
    if battery_pct < CRITICAL_BATTERY_PCT:
        return "critical"
    if battery_pct < LOW_BATTERY_PCT:
        return "low"
    return "good"


def vehicle_status(is_disabled: bool | None, is_reserved: bool | None) -> str:
    """Détermine le statut ; « désactivé » est prioritaire sur « réservé »."""
    if is_disabled is True:
        return "disabled"
    if is_reserved is True:
        return "reserved"
    if is_disabled is False and is_reserved is False:
        return "available"
    return "unknown"


def transform_vehicles(
    vehicles: list[dict[str, Any]], snapshot_at: datetime
) -> tuple[pd.DataFrame, QualityReport]:
    """Nettoie les véhicules bruts et retourne le tableau et son rapport qualité.

    Un véhicule sans identifiant ou sans position valide est rejeté. Une mesure
    invalide (batterie, autonomie, date) est mise à nul sans rejeter le véhicule.
    """
    records = [v for v in vehicles if isinstance(v, dict)]
    report = QualityReport(received=len(vehicles))
    df = pd.DataFrame(records).reindex(columns=SOURCE_COLUMNS)

    # Identifiant obligatoire (les entrées qui ne sont pas des objets sont incluses).
    ids = df["bike_id"].map(lambda v: v.strip() if isinstance(v, str) else "")
    df = df.assign(bike_id=ids)[ids != ""]
    report.rejected_missing_id = len(vehicles) - len(df)

    # Position obligatoire et située dans la zone acceptée.
    df = df.assign(
        latitude=_bounded_numbers(df["lat"], *LATITUDE_BOUNDS),
        longitude=_bounded_numbers(df["lon"], *LONGITUDE_BOUNDS),
    )
    positioned = df.dropna(subset=["latitude", "longitude"])
    report.rejected_coordinates = len(df) - len(positioned)

    # Date de remontée : secondes Unix, jamais dans le futur.
    seconds = _bounded_numbers(positioned["last_reported"], 1, 2**33)
    reported = pd.to_datetime(seconds, unit="s", utc=True)
    reported = reported.where(reported <= snapshot_at + CLOCK_TOLERANCE)

    # Doublons : on garde la remontée la plus récente de chaque véhicule.
    df = (
        positioned.assign(last_reported_at=reported)
        .sort_values("last_reported_at", na_position="first", kind="stable")
        .drop_duplicates(subset="bike_id", keep="last")
        .sort_values("bike_id")
        .reset_index(drop=True)
    )
    report.removed_duplicates = len(positioned) - len(df)

    # Unités : batterie 0-1 vers pourcentage, autonomie mètres vers kilomètres.
    battery = (_bounded_numbers(df["current_fuel_percent"], 0, 1) * 100).round(1)
    range_km = (
        _bounded_numbers(df["current_range_meters"], 0, MAX_RANGE_METERS) / 1000
    ).round(3)

    disabled = [_to_bool(v) for v in df["is_disabled"]]
    reserved = [_to_bool(v) for v in df["is_reserved"]]
    status = [vehicle_status(d, r) for d, r in zip(disabled, reserved)]
    types = df["vehicle_type_id"].map(
        lambda v: v if isinstance(v, str) and v else "unknown"
    )

    df = df.assign(
        snapshot_at=snapshot_at,
        vehicle_type_id=types,
        battery_pct=battery,
        battery_level=battery.map(battery_level),
        range_km=range_km,
        is_disabled=pd.array(disabled, dtype="boolean"),
        is_reserved=pd.array(reserved, dtype="boolean"),
        status=status,
        is_available=[s == "available" for s in status],
        is_stale=~(snapshot_at - df["last_reported_at"] <= STALE_AFTER),
    )

    report.kept = len(df)
    report.invalid_battery = int(df["battery_pct"].isna().sum())
    report.invalid_range = int(df["range_km"].isna().sum())
    report.unknown_status = status.count("unknown")
    report.stale = int(df["is_stale"].sum())
    return df[OUTPUT_COLUMNS], report


def transform_weather(
    payload: dict[str, Any] | None, snapshot_at: datetime
) -> dict[str, Any] | None:
    """Normalise la réponse Open-Meteo ; retourne None si elle est absente."""
    if payload is None:
        return None

    current = payload.get("current", {})
    result: dict[str, Any] = {"snapshot_at": snapshot_at, "observed_at": None}

    try:
        # Open-Meteo renvoie l'heure locale et son décalage par rapport à UTC.
        offset = timezone(timedelta(seconds=payload.get("utc_offset_seconds", 0)))
        local = datetime.fromisoformat(current["time"]).replace(tzinfo=offset)
        result["observed_at"] = local.astimezone(timezone.utc)
    except (KeyError, TypeError, ValueError):
        pass

    for column, (field, minimum, maximum) in WEATHER_FIELDS.items():
        value = _bounded_numbers(pd.Series([current.get(field)]), minimum, maximum)[0]
        result[column] = None if pd.isna(value) else float(value)
    return result
