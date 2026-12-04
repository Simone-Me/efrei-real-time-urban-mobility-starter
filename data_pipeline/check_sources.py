"""Point d'entrée du Starter Kit EFREI.

Ce programme vérifie l'accès aux deux sources et affiche un aperçu des données.
Il ne réalise volontairement ni ETL complet, ni stockage, ni dashboard :
ces développements font partie du travail demandé aux étudiants.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from data_pipeline.sources.dott_api import GBFSError, get_vehicles
from data_pipeline.sources.weather_api import WeatherAPIError, get_current_weather


def main() -> int:
    print("=" * 68)
    print("EFREI | REAL-TIME URBAN MOBILITY INTELLIGENCE")
    print("=" * 68)

    try:
        vehicles = get_vehicles()
        print(f"\n[DOTT] Véhicules récupérés : {len(vehicles)}")

        if vehicles:
            print("\n[DOTT] Aperçu des 5 premiers véhicules :")
            for vehicle in vehicles[:5]:
                print(
                    " - "
                    f"id={vehicle.get('bike_id')} | "
                    f"type={vehicle.get('vehicle_type_id')} | "
                    f"lat={vehicle.get('lat')} | "
                    f"lon={vehicle.get('lon')} | "
                    f"battery={vehicle.get('current_fuel_percent')} | "
                    f"range_m={vehicle.get('current_range_meters')} | "
                    f"disabled={vehicle.get('is_disabled')} | "
                    f"reserved={vehicle.get('is_reserved')}"
                )
        else:
            print("[DOTT] Aucun véhicule retourné par le flux.")

    except GBFSError as exc:
        print(f"\n[ERREUR DOTT] {exc}")
        return 1

    try:
        weather = get_current_weather()
        current = weather["current"]
        print("\n[OPEN-METEO] Conditions météo actuelles à Paris :")
        print(f" - Date/heure : {current.get('time')}")
        print(f" - Température : {current.get('temperature_2m')} °C")
        print(f" - Humidité : {current.get('relative_humidity_2m')} %")
        print(f" - Précipitations : {current.get('precipitation')} mm")
        print(f" - Vent : {current.get('wind_speed_10m')} km/h")

    except WeatherAPIError as exc:
        print(f"\n[ERREUR OPEN-METEO] {exc}")
        return 1

    print("\n[OK] Les deux sources sont accessibles.")
    print(
        "\nÉtape suivante : concevoir votre pipeline, "
        "vos stockages, votre API et votre application."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
