"""Modèles Pydantic des réponses de l'API."""
from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field


class Health(BaseModel):
    status: str = Field(description="ok si toutes les dépendances répondent, sinon degraded")
    postgres: bool
    cassandra: bool


class Vehicle(BaseModel):
    vehicle_id: str
    vehicle_type: str | None = None
    lat: float
    lon: float
    battery_pct: float | None = None
    range_km: float | None = None
    is_disabled: bool
    is_reserved: bool
    is_available: bool = Field(
        description="Estimation : ni désactivé ni réservé. Pas une garantie commerciale."
    )
    battery_level: str | None = Field(None, description="critical (<20) / low (20-40) / ok (>=40)")
    last_reported: datetime | None = None


class Kpis(BaseModel):
    total: int
    available: int
    avg_battery_pct: float | None
    critical: int = Field(description="Véhicules avec batterie < 20 %")
    disabled: int
    reserved: int
    avg_range_km: float | None


class StatusBreakdown(BaseModel):
    available: int
    disabled: int
    reserved: int


class FleetPoint(BaseModel):
    snapshot_ts: datetime
    total: int | None = None
    available: int | None = None
    critical: int | None = None
    avg_battery: float | None = None
    avg_range_km: float | None = None
    temperature_c: float | None = None
    precipitation_mm: float | None = None
    wind_kmh: float | None = None


class FleetHistory(BaseModel):
    start: date
    end: date
    points: list[FleetPoint]


class Weather(BaseModel):
    observed_at: datetime | None = None
    temperature_c: float | None = None
    humidity_pct: float | None = None
    precipitation_mm: float | None = None
    wind_kmh: float | None = None


class IngestionInfo(BaseModel):
    started_at: datetime | None = None
    finished_at: datetime | None = None
    status: str | None = None
    vehicle_count: int | None = None
