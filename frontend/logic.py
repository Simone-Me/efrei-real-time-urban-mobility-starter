"""Fonctions pures du dashboard (testées unitairement, sans Streamlit)."""
from __future__ import annotations

import math
from datetime import date
from typing import Any

import requests

CRITICAL_THRESHOLD = 20.0
LOW_THRESHOLD = 40.0

COLORS = {
    "critical": "#d62728",  # rouge
    "low": "#ff7f0e",       # orange
    "ok": "#2ca02c",        # vert
    "unknown": "#7f7f7f",   # gris
}
LEVEL_LABELS = {
    "critical": "Critique (< 20 %)",
    "low": "Faible (20–40 %)",
    "ok": "Correct (≥ 40 %)",
    "unknown": "Inconnue",
}


class ApiError(RuntimeError):
    """L'API backend est injoignable ou a renvoyé une erreur."""


def battery_level(pct: float | None) -> str:
    if pct is None or (isinstance(pct, float) and math.isnan(pct)):
        return "unknown"
    if pct < CRITICAL_THRESHOLD:
        return "critical"
    if pct < LOW_THRESHOLD:
        return "low"
    return "ok"


def battery_color(pct: float | None) -> str:
    """Couleur d'affichage : rouge < 20 %, orange 20–40 %, vert ≥ 40 %, gris si inconnue."""
    return COLORS[battery_level(pct)]


def build_query_params(filters: dict[str, Any]) -> dict[str, Any]:
    """Transforme les filtres de la barre latérale en paramètres d'URL de l'API.

    - les valeurs ``None`` / chaînes vides / "Tous" sont ignorées ;
    - une plage de batterie complète (0–100) n'est pas envoyée ;
    - ``critical_only`` est traduit en ``battery_level=critical`` ;
    - les booléens sont envoyés en minuscules (``true`` / ``false``).
    """
    params: dict[str, Any] = {}
    battery = filters.get("battery_range")
    if battery:
        low, high = battery
        if low > 0:
            params["min_battery"] = low
        if high < 100:
            params["max_battery"] = high
    if filters.get("min_range_km"):
        params["min_range_km"] = filters["min_range_km"]
    availability = filters.get("available")
    if availability in (True, False):
        params["available"] = str(availability).lower()
    vehicle_type = filters.get("vehicle_type")
    if vehicle_type and vehicle_type != "Tous":
        params["vehicle_type"] = vehicle_type
    if filters.get("critical_only"):
        params["battery_level"] = "critical"
        params.pop("min_battery", None)
        params.pop("max_battery", None)
    if filters.get("limit"):
        params["limit"] = int(filters["limit"])
    return params


def history_params(period: tuple[date, date] | list[date] | date) -> dict[str, str]:
    """Paramètres de /history/fleet à partir du sélecteur de dates Streamlit."""
    if isinstance(period, date):
        start = end = period
    elif len(period) == 1:
        start = end = period[0]
    else:
        start, end = period[0], period[1]
    return {"start": start.isoformat(), "end": end.isoformat()}


def fetch_json(url: str, params: dict[str, Any] | None = None, timeout: float = 10.0) -> Any:
    """GET JSON sur l'API ; lève ``ApiError`` avec un message lisible."""
    try:
        response = requests.get(url, params=params, timeout=timeout)
    except requests.RequestException as exc:
        raise ApiError(f"API injoignable ({url}) : {exc}") from exc
    if response.status_code == 404:
        return None
    if response.status_code >= 400:
        raise ApiError(f"Erreur API {response.status_code} sur {url} : {response.text[:200]}")
    try:
        return response.json()
    except ValueError as exc:
        raise ApiError(f"Réponse non JSON sur {url}") from exc


def vehicle_popup_html(vehicle: dict[str, Any]) -> str:
    """Fiche de détail affichée au clic sur un véhicule de la carte."""
    def fmt(value: Any, unit: str = "", digits: int = 0) -> str:
        if value is None or (isinstance(value, float) and math.isnan(value)):
            return "n/d"
        if isinstance(value, float):
            return f"{value:.{digits}f}{unit}"
        return f"{value}{unit}"

    status = "Disponible" if vehicle.get("is_available") else (
        "Désactivé" if vehicle.get("is_disabled") else "Réservé"
    )
    return (
        f"<b>{vehicle.get('vehicle_id', '?')}</b><br>"
        f"Type : {fmt(vehicle.get('vehicle_type'))}<br>"
        f"Batterie : {fmt(vehicle.get('battery_pct'), ' %')}<br>"
        f"Autonomie : {fmt(vehicle.get('range_km'), ' km', 1)}<br>"
        f"Statut : {status}<br>"
        f"Dernière remontée : {fmt(vehicle.get('last_reported'))}"
    )
