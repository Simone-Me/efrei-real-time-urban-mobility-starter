"""Point d'entrée du pipeline : exécute UN cycle d'ingestion puis se termine.

extraction (Dott + Open-Meteo) -> transformation -> PostgreSQL -> Cassandra
-> ligne dans ``ingestion_runs``.

La planification est assurée à l'extérieur (CronJob Kubernetes toutes les
10 minutes, ou ``docker compose run --rm etl`` en local).
Code de sortie : 0 si succès, 1 sinon.
"""
from __future__ import annotations

import logging
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, TypeVar

from data_pipeline import load_cassandra, load_postgres
from data_pipeline.config import ConfigError, Settings, load_settings
from data_pipeline.sources.dott_api import GBFSError, get_vehicles
from data_pipeline.sources.weather_api import WeatherAPIError, get_current_weather
from data_pipeline.transform import compute_fleet_stats, vehicles_to_dataframe, weather_to_record

logger = logging.getLogger("data_pipeline")

T = TypeVar("T")


@dataclass
class Dependencies:
    """Fonctions externes, remplaçables dans les tests."""

    fetch_vehicles: Callable[[], list[dict[str, Any]]] = get_vehicles
    fetch_weather: Callable[..., dict[str, Any]] = get_current_weather
    pg_connect: Callable[[Settings], Any] = load_postgres.connect
    cassandra_connect: Callable[[Settings], tuple[Any, Any]] = load_cassandra.connect
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))


def with_retries(
    action: Callable[[], T],
    attempts: int,
    delay_s: float,
    what: str,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Exécute ``action`` jusqu'à ``attempts`` fois (Cassandra met ~1 min à démarrer)."""
    for attempt in range(1, attempts + 1):
        try:
            return action()
        except Exception as exc:  # noqa: BLE001 - on relance après la dernière tentative
            if attempt == attempts:
                raise
            logger.warning("%s : tentative %d/%d échouée (%s), nouvel essai dans %.0fs",
                           what, attempt, attempts, exc, delay_s)
            sleep(delay_s)
    raise RuntimeError("attempts doit être >= 1")  # pragma: no cover


def _fetch_weather_record(settings: Settings, deps: Dependencies) -> dict[str, Any] | None:
    """La météo est un enrichissement : son échec n'interrompt pas le cycle."""
    try:
        payload = deps.fetch_weather(
            latitude=settings.weather_latitude, longitude=settings.weather_longitude
        )
        return weather_to_record(payload)
    except (WeatherAPIError, ValueError) as exc:
        logger.warning("Météo indisponible, cycle poursuivi sans météo : %s", exc)
        return None


def run_once(settings: Settings, deps: Dependencies | None = None) -> int:
    """Exécute un cycle complet. Renvoie le code de sortie (0 = succès)."""
    deps = deps or Dependencies()
    started_at = deps.clock()

    pg = with_retries(lambda: deps.pg_connect(settings), settings.db_connect_attempts,
                      settings.db_connect_delay_s, "Connexion PostgreSQL", deps.sleep)
    cluster = None
    run_id = None
    try:
        load_postgres.ensure_schema(pg)
        run_id = load_postgres.start_run(pg, started_at)

        # 1. Extraction
        raw_vehicles = deps.fetch_vehicles()
        weather = _fetch_weather_record(settings, deps)

        # 2. Transformation
        df = vehicles_to_dataframe(raw_vehicles, now=started_at)
        stats = compute_fleet_stats(df)
        logger.info("Extraction : %d véhicules bruts, %d après nettoyage", len(raw_vehicles), len(df))

        # 3. Données courantes -> PostgreSQL
        load_postgres.upsert_vehicles(pg, df, started_at)
        if weather is not None:
            load_postgres.upsert_weather(pg, weather)

        # 4. Historique -> Cassandra
        cluster, session = with_retries(lambda: deps.cassandra_connect(settings),
                                        settings.db_connect_attempts, settings.db_connect_delay_s,
                                        "Connexion Cassandra", deps.sleep)
        load_cassandra.ensure_schema(session, settings.cassandra_keyspace,
                                     settings.cassandra_dc, settings.cassandra_rf)
        load_cassandra.insert_snapshots(session, settings.cassandra_keyspace, df, started_at)
        load_cassandra.insert_fleet_stats(session, settings.cassandra_keyspace, stats, weather, started_at)

        load_postgres.finish_run(pg, run_id, deps.clock(), "success", vehicle_count=len(df))
        logger.info("Cycle terminé : %s", stats)
        return 0
    except GBFSError as exc:
        logger.error("Source Dott indisponible : %s", exc)
        _mark_failed(pg, run_id, deps, f"GBFSError: {exc}")
        return 1
    except Exception as exc:  # noqa: BLE001 - toute erreur doit être tracée dans ingestion_runs
        logger.exception("Échec du cycle d'ingestion")
        _mark_failed(pg, run_id, deps, f"{type(exc).__name__}: {exc}")
        return 1
    finally:
        if cluster is not None:
            cluster.shutdown()
        pg.close()


def _mark_failed(pg: Any, run_id: int | None, deps: Dependencies, error: str) -> None:
    if run_id is None:
        return
    try:
        pg.rollback()
        load_postgres.finish_run(pg, run_id, deps.clock(), "failed", error=error[:2000])
    except Exception:  # noqa: BLE001
        logger.exception("Impossible d'enregistrer l'échec dans ingestion_runs")


def main() -> int:
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:  # pragma: no cover - python-dotenv est dans requirements.txt
        pass
    try:
        settings = load_settings()
    except ConfigError as exc:
        logging.basicConfig(level=logging.INFO)
        logger.error("Configuration invalide : %s", exc)
        return 2
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
    )
    return run_once(settings)


if __name__ == "__main__":
    sys.exit(main())
