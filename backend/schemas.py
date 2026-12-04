"""Paramètres de filtrage et formats de réponse de l'API."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

Status = Literal["available", "reserved", "disabled", "unknown"]
BatteryLevel = Literal["critical", "low", "good", "unknown"]


class VehicleFilters(BaseModel):
    """Filtres communs à la liste des véhicules et aux indicateurs."""

    min_battery: float | None = Field(None, ge=0, le=100, description="Batterie >= %")
    battery_below: float | None = Field(
        None, ge=0, le=100, description="Batterie strictement inférieure à %"
    )
    min_range_km: float | None = Field(None, ge=0)
    max_range_km: float | None = Field(None, ge=0)
    available: bool | None = None
    status: Status | None = None
    battery_level: BatteryLevel | None = None
    vehicle_type: str | None = Field(None, max_length=100)

    @model_validator(mode="after")
    def check_bounds(self) -> VehicleFilters:
        if None not in (self.min_range_km, self.max_range_km):
            if self.min_range_km > self.max_range_km:
                raise ValueError("min_range_km doit être inférieur à max_range_km")
        if None not in (self.min_battery, self.battery_below):
            if self.min_battery >= self.battery_below:
                raise ValueError("min_battery doit être inférieur à battery_below")
        return self


class VehicleQuery(VehicleFilters):
    """Filtres de la liste, avec pagination."""

    limit: int = Field(10_000, ge=1, le=20_000)
    offset: int = Field(0, ge=0)


class Vehicle(BaseModel):
    bike_id: str
    vehicle_type_id: str
    latitude: float
    longitude: float
    battery_pct: float | None
    battery_level: BatteryLevel
    range_km: float | None
    is_disabled: bool | None
    is_reserved: bool | None
    status: Status
    is_available: bool
    last_reported_at: datetime | None
    is_stale: bool
    snapshot_at: datetime


class VehicleList(BaseModel):
    total: int = Field(description="Véhicules correspondant aux filtres")
    items: list[Vehicle]


class Kpis(BaseModel):
    total_vehicles: int
    available: int
    disabled: int
    reserved: int
    critical_battery: int
    low_battery: int
    avg_battery_pct: float | None
    avg_range_km: float | None
    last_ingestion_at: datetime | None


class Ingestion(BaseModel):
    snapshot_at: datetime
    vehicle_count: int
    quality: dict[str, int]
    cassandra_status: Literal["pending", "success", "failed"]
    recorded_at: datetime


class HistoryPoint(BaseModel):
    snapshot_at: datetime
    total_vehicles: int
    available: int
    disabled: int
    reserved: int
    critical_battery: int
    low_battery: int
    avg_battery_pct: float | None
    avg_range_km: float | None
    temperature_c: float | None


class Health(BaseModel):
    status: Literal["ok", "degraded", "unavailable"]
    postgres: bool
    cassandra: bool
