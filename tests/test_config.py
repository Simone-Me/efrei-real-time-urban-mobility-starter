import pytest

from data_pipeline.config import ConfigError, load_settings

BASE_ENV = {"POSTGRES_PASSWORD": "secret"}


def test_defaults():
    s = load_settings(BASE_ENV)
    assert s.postgres_host == "postgres"
    assert s.postgres_port == 5432
    assert s.cassandra_hosts == ("cassandra",)
    assert s.cassandra_rf == 1
    assert s.cassandra_consistency == "LOCAL_QUORUM"
    assert s.weather_latitude == pytest.approx(48.8566)
    assert s.db_connect_attempts == 10


def test_custom_values():
    env = {
        **BASE_ENV,
        "POSTGRES_HOST": "db",
        "CASSANDRA_HOSTS": "c0, c1 ,c2",
        "CASSANDRA_RF": "3",
        "CASSANDRA_CONSISTENCY": "quorum",
        "WEATHER_LATITUDE": "48.9",
        "DB_CONNECT_ATTEMPTS": "0",
        "DB_CONNECT_DELAY_S": "-5",
        "LOG_LEVEL": "debug",
    }
    s = load_settings(env)
    assert s.postgres_host == "db"
    assert s.cassandra_hosts == ("c0", "c1", "c2")
    assert s.cassandra_rf == 3
    assert s.cassandra_consistency == "QUORUM"
    assert s.weather_latitude == pytest.approx(48.9)
    assert s.db_connect_attempts == 1
    assert s.db_connect_delay_s == 0
    assert s.log_level == "DEBUG"


def test_reads_os_environ(monkeypatch):
    monkeypatch.setenv("POSTGRES_PASSWORD", "from-env")
    assert load_settings().postgres_password == "from-env"


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"POSTGRES_PASSWORD": ""},
        {**BASE_ENV, "CASSANDRA_HOSTS": " , "},
        {**BASE_ENV, "CASSANDRA_RF": "0"},
        {**BASE_ENV, "CASSANDRA_RF": "three"},
        {**BASE_ENV, "WEATHER_LATITUDE": "north"},
    ],
)
def test_invalid_config(env):
    with pytest.raises(ConfigError):
        load_settings(env)
