CREATE TABLE IF NOT EXISTS vehicles_current (
    vehicle_id    TEXT PRIMARY KEY,
    vehicle_type  TEXT,
    lat           DOUBLE PRECISION NOT NULL,
    lon           DOUBLE PRECISION NOT NULL,
    battery_pct   DOUBLE PRECISION,
    range_km      DOUBLE PRECISION,
    is_disabled   BOOLEAN NOT NULL,
    is_reserved   BOOLEAN NOT NULL,
    is_available  BOOLEAN NOT NULL,
    battery_level TEXT,
    last_reported TIMESTAMPTZ,
    ingested_at   TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS weather_current (
    id            INT PRIMARY KEY DEFAULT 1,
    observed_at   TIMESTAMPTZ,
    temperature_c DOUBLE PRECISION,
    humidity_pct  DOUBLE PRECISION,
    precipitation_mm DOUBLE PRECISION,
    wind_kmh      DOUBLE PRECISION
);
CREATE TABLE IF NOT EXISTS ingestion_runs (
    id            SERIAL PRIMARY KEY,
    started_at    TIMESTAMPTZ NOT NULL,
    finished_at   TIMESTAMPTZ,
    status        TEXT NOT NULL,          -- success / failed
    vehicle_count INT,
    error         TEXT
);
