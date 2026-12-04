-- PostgreSQL : état courant de la flotte, météo et journal des ingestions.

CREATE TABLE IF NOT EXISTS ingestions (
    snapshot_at      TIMESTAMPTZ PRIMARY KEY,
    vehicle_count    INTEGER     NOT NULL CHECK (vehicle_count >= 0),
    quality          JSONB       NOT NULL,
    cassandra_status TEXT        NOT NULL DEFAULT 'pending'
        CHECK (cassandra_status IN ('pending', 'success', 'failed')),
    error            TEXT,
    recorded_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Contient uniquement le dernier snapshot : remplacé à chaque collecte.
CREATE TABLE IF NOT EXISTS vehicles_current (
    bike_id          TEXT             PRIMARY KEY,
    vehicle_type_id  TEXT             NOT NULL,
    latitude         DOUBLE PRECISION NOT NULL,
    longitude        DOUBLE PRECISION NOT NULL,
    battery_pct      DOUBLE PRECISION CHECK (battery_pct BETWEEN 0 AND 100),
    battery_level    TEXT             NOT NULL
        CHECK (battery_level IN ('critical', 'low', 'good', 'unknown')),
    range_km         DOUBLE PRECISION CHECK (range_km >= 0),
    is_disabled      BOOLEAN,
    is_reserved      BOOLEAN,
    status           TEXT             NOT NULL
        CHECK (status IN ('available', 'reserved', 'disabled', 'unknown')),
    is_available     BOOLEAN          NOT NULL,
    last_reported_at TIMESTAMPTZ,
    is_stale         BOOLEAN          NOT NULL,
    snapshot_at      TIMESTAMPTZ      NOT NULL REFERENCES ingestions (snapshot_at)
);

CREATE INDEX IF NOT EXISTS idx_vehicles_battery ON vehicles_current (battery_pct);
CREATE INDEX IF NOT EXISTS idx_vehicles_status ON vehicles_current (status);
CREATE INDEX IF NOT EXISTS idx_vehicles_type ON vehicles_current (vehicle_type_id);

CREATE TABLE IF NOT EXISTS weather_observations (
    snapshot_at      TIMESTAMPTZ PRIMARY KEY REFERENCES ingestions (snapshot_at),
    observed_at      TIMESTAMPTZ,
    temperature_c    DOUBLE PRECISION,
    humidity_pct     DOUBLE PRECISION,
    precipitation_mm DOUBLE PRECISION,
    wind_speed_kmh   DOUBLE PRECISION
);
