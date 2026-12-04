"""Transformations pures des données brutes Dott GBFS et Open-Meteo.

Aucune fonction de ce module ne fait d'appel réseau ni d'accès base de données :
elles prennent des données en entrée et renvoient de nouvelles données, ce qui
les rend simples à tester unitairement.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np
import pandas as pd

# Emprise géographique acceptée : Paris et petite couronne.
LAT_MIN, LAT_MAX = 48.6, 49.1
LON_MIN, LON_MAX = 2.0, 2.7

# Seuils de niveau de batterie (en %).
BATTERY_CRITICAL_THRESHOLD = 20.0
BATTERY_LOW_THRESHOLD = 40.0

VEHICLE_COLUMNS = [
    "vehicle_id",
    "vehicle_type",
    "lat",
    "lon",
    "battery_pct",
    "range_km",
    "is_disabled",
    "is_reserved",
    "last_reported",
    "is_available",
    "battery_level",
]

_TRUE_STRINGS = {"true", "1", "yes", "y", "t"}


def _to_bool(value: Any) -> bool:
    """Convertit une valeur GBFS en booléen ; absent ou inconnu -> False."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float, np.integer, np.floating)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in _TRUE_STRINGS
    return False


def _numeric_column(df: pd.DataFrame, name: str) -> pd.Series:
    """Renvoie une colonne numérique (NaN si absente ou non convertible)."""
    if name not in df.columns:
        return pd.Series(np.nan, index=df.index, dtype="float64")
    return pd.to_numeric(df[name], errors="coerce").astype("float64")


def _bool_column(df: pd.DataFrame, name: str) -> pd.Series:
    if name not in df.columns:
        return pd.Series(False, index=df.index, dtype="bool")
    return df[name].map(_to_bool).astype("bool")


def classify_battery(battery_pct: float | None) -> str:
    """Classe un niveau de batterie : critical (<20), low (20 à <40), ok (>=40).

    Renvoie "unknown" si la valeur est absente.
    """
    if battery_pct is None or pd.isna(battery_pct):
        return "unknown"
    if battery_pct < BATTERY_CRITICAL_THRESHOLD:
        return "critical"
    if battery_pct < BATTERY_LOW_THRESHOLD:
        return "low"
    return "ok"


def vehicles_to_dataframe(
    raw: list[dict[str, Any]],
    now: datetime | None = None,
) -> pd.DataFrame:
    """Nettoie et normalise la liste brute ``data.bikes`` du flux free_bike_status.

    Règles appliquées :
    - renommage ``bike_id`` -> ``vehicle_id``, ``vehicle_type_id`` -> ``vehicle_type`` ;
    - ``current_fuel_percent`` (0–1 en GBFS) -> ``battery_pct`` (0–100, borné,
      NaN si absent) ;
    - ``current_range_meters`` -> ``range_km`` ;
    - ``is_disabled`` / ``is_reserved`` -> booléens (False si absents) ;
    - ``last_reported`` (epoch en secondes) -> datetime UTC ; une date située
      dans le futur (par rapport à ``now``) est aberrante et remplacée par NaT ;
    - suppression des lignes sans ``vehicle_id`` ou hors de l'emprise
      Paris + petite couronne (lat 48.6–49.1, lon 2.0–2.7) ;
    - dédoublonnage sur ``vehicle_id`` en gardant le ``last_reported`` le plus récent ;
    - ``is_available = not is_disabled and not is_reserved`` ;
    - ``battery_level`` : critical / low / ok / unknown.

    Note : ``is_available`` est une ESTIMATION dérivée des indicateurs GBFS.
    Elle ne garantit pas qu'un véhicule soit réellement louable (état physique,
    zone de restriction, règles commerciales Dott non publiées...).

    :param raw: liste de dictionnaires tels que renvoyés par ``get_vehicles()``.
    :param now: instant de référence (UTC) pour détecter les dates futures ;
        par défaut l'heure courante. Paramètre utile pour les tests.
    """
    if not raw:
        return pd.DataFrame(columns=VEHICLE_COLUMNS)

    now = now or datetime.now(timezone.utc)
    src = pd.DataFrame([r for r in raw if isinstance(r, dict)])
    if src.empty:
        return pd.DataFrame(columns=VEHICLE_COLUMNS)

    df = pd.DataFrame(index=src.index)

    vehicle_id = src.get("bike_id", pd.Series(None, index=src.index, dtype="object"))
    df["vehicle_id"] = vehicle_id.map(
        lambda v: str(v).strip() if v is not None and not pd.isna(v) else None
    ).replace("", None)
    df["vehicle_type"] = src.get(
        "vehicle_type_id", pd.Series(None, index=src.index, dtype="object")
    )

    df["lat"] = _numeric_column(src, "lat")
    df["lon"] = _numeric_column(src, "lon")

    df["battery_pct"] = (_numeric_column(src, "current_fuel_percent") * 100).clip(0, 100)
    df["range_km"] = _numeric_column(src, "current_range_meters") / 1000

    df["is_disabled"] = _bool_column(src, "is_disabled")
    df["is_reserved"] = _bool_column(src, "is_reserved")

    last_reported = pd.to_datetime(
        _numeric_column(src, "last_reported"), unit="s", utc=True, errors="coerce"
    )
    df["last_reported"] = last_reported.where(last_reported <= pd.Timestamp(now))

    # Filtrage : identifiant obligatoire et coordonnées dans l'emprise.
    in_area = df["lat"].between(LAT_MIN, LAT_MAX) & df["lon"].between(LON_MIN, LON_MAX)
    df = df[df["vehicle_id"].notna() & in_area]

    # Dédoublonnage : on garde le relevé le plus récent (NaT considéré le plus ancien).
    df = (
        df.sort_values("last_reported", na_position="first", kind="stable")
        .drop_duplicates(subset="vehicle_id", keep="last")
        .sort_index()
    )

    df["is_available"] = ~df["is_disabled"] & ~df["is_reserved"]
    df["battery_level"] = df["battery_pct"].map(classify_battery)

    return df[VEHICLE_COLUMNS].reset_index(drop=True)


def _mean_or_none(series: pd.Series) -> float | None:
    value = series.mean()
    return None if pd.isna(value) else round(float(value), 1)


def compute_fleet_stats(df: pd.DataFrame) -> dict[str, Any]:
    """Calcule les KPI de la flotte à partir du DataFrame de ``vehicles_to_dataframe``.

    Les moyennes ignorent les valeurs manquantes et valent ``None`` si aucune
    valeur n'est disponible.
    """
    if df.empty:
        return {
            "total": 0,
            "available": 0,
            "avg_battery_pct": None,
            "critical": 0,
            "disabled": 0,
            "reserved": 0,
            "avg_range_km": None,
        }

    return {
        "total": int(len(df)),
        "available": int(df["is_available"].sum()),
        "avg_battery_pct": _mean_or_none(df["battery_pct"]),
        "critical": int((df["battery_level"] == "critical").sum()),
        "disabled": int(df["is_disabled"].sum()),
        "reserved": int(df["is_reserved"].sum()),
        "avg_range_km": _mean_or_none(df["range_km"]),
    }


def _float_or_none(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return None if np.isnan(result) else result


def weather_to_record(payload: dict[str, Any]) -> dict[str, Any]:
    """Aplatit une réponse Open-Meteo en un enregistrement prêt à stocker.

    Accepte la réponse de l'API (mesures dans ``payload["current"]``) ou un
    format déjà aplati (mesures à la racine, comme dans ``data/sample.json``).

    ``observed_at`` est converti en UTC grâce à ``utc_offset_seconds``
    (heure locale renvoyée par Open-Meteo avec ``timezone=Europe/Paris``).

    :raises ValueError: si le payload n'est pas un dictionnaire ou ne contient
        aucune mesure météo.
    """
    if not isinstance(payload, dict):
        raise ValueError("Le payload météo doit être un dictionnaire.")

    current = payload.get("current")
    if current is None and "temperature_2m" in payload:
        current = payload
    if not isinstance(current, dict):
        raise ValueError("Aucune mesure météo ('current') dans le payload.")

    observed_at = None
    raw_time = current.get("time")
    if raw_time:
        try:
            parsed = datetime.fromisoformat(str(raw_time))
        except ValueError:
            parsed = None
        if parsed is not None:
            if parsed.tzinfo is None:
                offset = int(payload.get("utc_offset_seconds") or 0)
                parsed = parsed.replace(tzinfo=timezone(timedelta(seconds=offset)))
            observed_at = parsed.astimezone(timezone.utc)

    return {
        "observed_at": observed_at,
        "latitude": _float_or_none(payload.get("latitude")),
        "longitude": _float_or_none(payload.get("longitude")),
        "temperature_c": _float_or_none(current.get("temperature_2m")),
        "humidity_pct": _float_or_none(current.get("relative_humidity_2m")),
        "precipitation_mm": _float_or_none(current.get("precipitation")),
        "wind_speed_kmh": _float_or_none(current.get("wind_speed_10m")),
    }
