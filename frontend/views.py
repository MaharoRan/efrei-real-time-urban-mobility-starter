"""Préparation des données affichées (fonctions pures, sans Streamlit)."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

PARIS = ZoneInfo("Europe/Paris")
MAX_RANGE_KM = 100
MAX_PERIOD_DAYS = 31
UNKNOWN = "—"

BATTERY_LABELS = {
    "critical": "Critique (< 20 %)",
    "low": "Faible (20 à < 40 %)",
    "good": "Correct (≥ 40 %)",
    "unknown": "Inconnu",
}
BATTERY_COLORS = {
    "critical": "#dc3c3d",
    "low": "#f18a59",
    "good": "#0aac23",
    "unknown": "#9c9c9c",
}
STATUS_LABELS = {
    "available": "Disponible",
    "reserved": "Réservé",
    "disabled": "Désactivé",
    "unknown": "Inconnu",
}
AVAILABILITY = {"Tous": None, "Disponibles": True, "Non disponibles": False}
PERIODS = {
    "Dernière heure": timedelta(hours=1),
    "6 dernières heures": timedelta(hours=6),
    "24 dernières heures": timedelta(hours=24),
    "7 derniers jours": timedelta(days=7),
    "31 derniers jours": timedelta(days=31),
}
CUSTOM_PERIOD = "Personnalisée"


def build_filters(
    critical_only: bool = False,
    battery: tuple[int, int] = (0, 100),
    range_km: tuple[int, int] = (0, MAX_RANGE_KM),
    availability: str = "Tous",
    vehicle_type: str | None = None,
) -> dict[str, Any]:
    """Traduit les choix de l'utilisateur en paramètres de l'API.

    Un curseur laissé à sa borne ne filtre pas, pour conserver les véhicules dont
    la valeur est inconnue. Le raccourci « critiques » remplace le curseur.
    """
    filters: dict[str, Any] = {}
    if critical_only:
        filters["battery_below"] = 20
    else:
        low, high = battery
        if low > 0:
            filters["min_battery"] = low
        if high < 100:
            # L'API exige une borne haute strictement supérieure à la borne basse.
            filters["battery_below"] = max(high, low + 1)
    if range_km[0] > 0:
        filters["min_range_km"] = range_km[0]
    if range_km[1] < MAX_RANGE_KM:
        filters["max_range_km"] = range_km[1]
    if AVAILABILITY[availability] is not None:
        filters["available"] = AVAILABILITY[availability]
    if vehicle_type:
        filters["vehicle_type"] = vehicle_type
    return filters


def preset_period(name: str, now: datetime | None = None) -> tuple[datetime, datetime]:
    end = now or datetime.now(timezone.utc)
    return end - PERIODS[name], end


def custom_period(first: date, last: date) -> tuple[datetime, datetime]:
    """Journées entières, à l'heure de Paris."""
    if first > last:
        raise ValueError("La date de début doit précéder la date de fin.")
    if (last - first).days >= MAX_PERIOD_DAYS:
        raise ValueError(f"La période ne peut pas dépasser {MAX_PERIOD_DAYS} jours.")
    start = datetime.combine(first, time.min, PARIS)
    end = datetime.combine(last, time(23, 59, 59), PARIS)
    # Un changement d'heure peut allonger la période d'une heure.
    return max(start, end - timedelta(days=MAX_PERIOD_DAYS)), end


def format_datetime(value: str | None) -> str:
    """Date ISO de l'API affichée à l'heure de Paris."""
    if not value:
        return UNKNOWN
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return moment.astimezone(PARIS).strftime("%d/%m/%Y à %H:%M:%S")


def format_number(value: float | None, unit: str = "", decimals: int = 0) -> str:
    if value is None or pd.isna(value):
        return UNKNOWN
    text = f"{value:,.{decimals}f}".replace(",", " ").replace(".", ",")
    return f"{text} {unit}".strip()


def kpi_tiles(kpis: dict) -> list[tuple[str, str]]:
    """Les 8 indicateurs du tableau de bord, dans l'ordre d'affichage."""
    return [
        ("Véhicules", format_number(kpis["total_vehicles"])),
        ("Disponibles", format_number(kpis["available"])),
        ("Désactivés", format_number(kpis["disabled"])),
        ("Réservés", format_number(kpis["reserved"])),
        ("Critiques (< 20 %)", format_number(kpis["critical_battery"])),
        ("Batterie faible (20 à < 40 %)", format_number(kpis["low_battery"])),
        ("Batterie moyenne", format_number(kpis["avg_battery_pct"], "%", 1)),
        ("Autonomie moyenne", format_number(kpis["avg_range_km"], "km", 1)),
    ]


def vehicles_frame(items: list[dict]) -> pd.DataFrame:
    columns = [
        "bike_id",
        "vehicle_type_id",
        "latitude",
        "longitude",
        "battery_pct",
        "battery_level",
        "range_km",
        "status",
        "is_stale",
        "last_reported_at",
    ]
    return pd.DataFrame(items, columns=columns)


def history_frame(points: list[dict]) -> pd.DataFrame:
    """Historique trié, avec les dates converties à l'heure de Paris."""
    columns = ["snapshot_at", "avg_battery_pct", "critical_battery", "temperature_c"]
    frame = pd.DataFrame(points, columns=columns)
    moments = pd.to_datetime(frame["snapshot_at"], utc=True, format="ISO8601")
    # Sans fuseau, les graphiques affichent bien l'heure de Paris.
    frame["snapshot_at"] = moments.dt.tz_convert(PARIS).dt.tz_localize(None)
    return frame.sort_values("snapshot_at", ignore_index=True)


def vehicle_types(items: list[dict]) -> list[str]:
    return sorted({item["vehicle_type_id"] for item in items})


def vehicle_details(vehicle: dict) -> list[tuple[str, str]]:
    """Fiche d'un véhicule sélectionné sur la carte."""
    return [
        ("Identifiant", vehicle["bike_id"]),
        ("Type", vehicle["vehicle_type_id"]),
        ("Batterie", format_number(vehicle["battery_pct"], "%", 1)),
        ("Niveau", BATTERY_LABELS[vehicle["battery_level"]]),
        ("Autonomie", format_number(vehicle["range_km"], "km", 1)),
        ("Statut", STATUS_LABELS[vehicle["status"]]),
        ("Position", f"{vehicle['latitude']:.5f}, {vehicle['longitude']:.5f}"),
        ("Dernière remontée", format_datetime(vehicle["last_reported_at"])),
        ("Donnée ancienne (> 1 h)", "Oui" if vehicle["is_stale"] else "Non"),
    ]
