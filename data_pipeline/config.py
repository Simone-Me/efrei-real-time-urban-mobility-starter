"""Lecture de la configuration du pipeline depuis les variables d'environnement.

Aucun secret n'a de valeur par défaut : ``POSTGRES_PASSWORD`` doit être fourni
par l'environnement (fichier ``.env`` en local, Secret Kubernetes en production).
"""
from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass


class ConfigError(ValueError):
    """Variable d'environnement absente ou invalide."""


@dataclass(frozen=True)
class Settings:
    postgres_host: str
    postgres_port: int
    postgres_db: str
    postgres_user: str
    postgres_password: str
    cassandra_hosts: tuple[str, ...]
    cassandra_port: int
    cassandra_keyspace: str
    cassandra_dc: str
    cassandra_rf: int
    cassandra_consistency: str
    weather_latitude: float
    weather_longitude: float
    db_connect_attempts: int
    db_connect_delay_s: float
    log_level: str


def _get_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name, str(default))
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} doit être un entier (valeur reçue : {raw!r}).") from exc


def _get_float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name, str(default))
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} doit être un nombre (valeur reçue : {raw!r}).") from exc


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Construit la configuration à partir de ``env`` (par défaut ``os.environ``)."""
    env = os.environ if env is None else env

    password = env.get("POSTGRES_PASSWORD")
    if not password:
        raise ConfigError("POSTGRES_PASSWORD est obligatoire.")

    hosts = tuple(h.strip() for h in env.get("CASSANDRA_HOSTS", "cassandra").split(",") if h.strip())
    if not hosts:
        raise ConfigError("CASSANDRA_HOSTS ne contient aucun hôte.")

    rf = _get_int(env, "CASSANDRA_RF", 1)
    if rf < 1:
        raise ConfigError("CASSANDRA_RF doit être supérieur ou égal à 1.")

    return Settings(
        postgres_host=env.get("POSTGRES_HOST", "postgres"),
        postgres_port=_get_int(env, "POSTGRES_PORT", 5432),
        postgres_db=env.get("POSTGRES_DB", "mobility"),
        postgres_user=env.get("POSTGRES_USER", "mobility"),
        postgres_password=password,
        cassandra_hosts=hosts,
        cassandra_port=_get_int(env, "CASSANDRA_PORT", 9042),
        cassandra_keyspace=env.get("CASSANDRA_KEYSPACE", "mobility"),
        cassandra_dc=env.get("CASSANDRA_DC", "datacenter1"),
        cassandra_rf=rf,
        cassandra_consistency=env.get("CASSANDRA_CONSISTENCY", "LOCAL_QUORUM").upper(),
        weather_latitude=_get_float(env, "WEATHER_LATITUDE", 48.8566),
        weather_longitude=_get_float(env, "WEATHER_LONGITUDE", 2.3522),
        db_connect_attempts=max(1, _get_int(env, "DB_CONNECT_ATTEMPTS", 10)),
        db_connect_delay_s=max(0.0, _get_float(env, "DB_CONNECT_DELAY_S", 10.0)),
        log_level=env.get("LOG_LEVEL", "INFO").upper(),
    )
