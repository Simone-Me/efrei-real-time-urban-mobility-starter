-- créé par le code : CREATE KEYSPACE IF NOT EXISTS mobility
--   WITH replication = {'class': 'NetworkTopologyStrategy', 'datacenter1': <RF>};

CREATE TABLE IF NOT EXISTS mobility.vehicle_snapshots (
    vehicle_id   text,
    snapshot_ts  timestamp,
    lat double, lon double,
    battery_pct double, range_km double,
    is_disabled boolean, is_reserved boolean,
    PRIMARY KEY ((vehicle_id), snapshot_ts)
) WITH CLUSTERING ORDER BY (snapshot_ts DESC)
  AND default_time_to_live = 604800;   -- 7 jours, pour ne pas saturer le disque

CREATE TABLE IF NOT EXISTS mobility.fleet_stats (
    day          date,
    snapshot_ts  timestamp,
    total int, available int, disabled int, reserved int, critical int,
    avg_battery double, avg_range_km double,
    temperature_c double, precipitation_mm double, wind_kmh double,
    PRIMARY KEY ((day), snapshot_ts)
) WITH CLUSTERING ORDER BY (snapshot_ts DESC);
