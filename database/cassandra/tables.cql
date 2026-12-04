-- Cassandra : historique des snapshots. Une table par requête.

-- Requête : évolution des indicateurs de la flotte sur une période.
-- Clé de partition : le jour (au plus 1440 lignes par partition).
-- Clé de clustering : l'instant du snapshot, du plus récent au plus ancien.
CREATE TABLE IF NOT EXISTS mobility.snapshot_metrics (
    day              date,
    snapshot_at      timestamp,
    total_vehicles   int,
    available        int,
    disabled         int,
    reserved         int,
    critical_battery int,
    low_battery      int,
    avg_battery_pct  double,
    avg_range_km     double,
    temperature_c    double,
    PRIMARY KEY ((day), snapshot_at)
) WITH CLUSTERING ORDER BY (snapshot_at DESC)
  AND default_time_to_live = 7776000;  -- 90 jours

-- Requête : historique d'un véhicule sur une journée.
-- Clé de partition : véhicule et jour, pour borner la taille des partitions.
CREATE TABLE IF NOT EXISTS mobility.vehicle_history (
    bike_id         text,
    day             date,
    snapshot_at     timestamp,
    vehicle_type_id text,
    latitude        double,
    longitude       double,
    battery_pct     double,
    range_km        double,
    status          text,
    PRIMARY KEY ((bike_id, day), snapshot_at)
) WITH CLUSTERING ORDER BY (snapshot_at DESC)
  AND default_time_to_live = 604800;  -- 7 jours : environ 1,4 million de lignes par jour
