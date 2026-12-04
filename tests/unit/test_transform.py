"""Tests des règles de nettoyage et de normalisation."""
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from data_pipeline import transform

SNAPSHOT_AT = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)


def seconds_ago(seconds):
    return int((SNAPSHOT_AT - timedelta(seconds=seconds)).timestamp())


def make_vehicle(**overrides):
    vehicle = {
        "bike_id": "bike-001",
        "vehicle_type_id": "dott_bicycle",
        "lat": 48.8566,
        "lon": 2.3522,
        "current_fuel_percent": 0.75,
        "current_range_meters": 45000,
        "is_disabled": False,
        "is_reserved": False,
        "last_reported": seconds_ago(60),
    }
    vehicle.update(overrides)
    return vehicle


def transform_one(**overrides):
    frame, report = transform.transform_vehicles(
        [make_vehicle(**overrides)], SNAPSHOT_AT
    )
    return frame.iloc[0], report


def test_valid_vehicle_is_normalized():
    row, report = transform_one()

    assert row["battery_pct"] == 75.0
    assert row["range_km"] == 45.0
    assert row["battery_level"] == "good"
    assert row["status"] == "available"
    assert bool(row["is_available"]) is True
    assert bool(row["is_stale"]) is False
    assert row["last_reported_at"] == SNAPSHOT_AT - timedelta(seconds=60)
    assert report.received == report.kept == 1


@pytest.mark.parametrize(
    ("battery", "expected"),
    [
        (0, "critical"),
        (19.9, "critical"),
        (20, "low"),
        (39.9, "low"),
        (40, "good"),
        (100, "good"),
        (None, "unknown"),
        (float("nan"), "unknown"),
    ],
)
def test_battery_level_thresholds(battery, expected):
    assert transform.battery_level(battery) == expected


@pytest.mark.parametrize(
    ("disabled", "reserved", "expected"),
    [
        (False, False, "available"),
        (True, False, "disabled"),
        (True, True, "disabled"),
        (False, True, "reserved"),
        (None, True, "reserved"),
        (None, False, "unknown"),
        (False, None, "unknown"),
    ],
)
def test_vehicle_status(disabled, reserved, expected):
    assert transform.vehicle_status(disabled, reserved) == expected


@pytest.mark.parametrize("value", [-0.1, 1.5, 75, "abc", None, True])
def test_invalid_battery_becomes_null(value):
    row, report = transform_one(current_fuel_percent=value)

    assert pd.isna(row["battery_pct"])
    assert row["battery_level"] == "unknown"
    assert report.invalid_battery == 1


@pytest.mark.parametrize("value", [-1, 100_001, "abc", None])
def test_invalid_range_becomes_null(value):
    row, report = transform_one(current_range_meters=value)

    assert pd.isna(row["range_km"])
    assert report.invalid_range == 1


@pytest.mark.parametrize("value", ["false", 2, None, [1]])
def test_unreadable_flag_gives_unknown_status(value):
    row, report = transform_one(is_disabled=value)

    assert pd.isna(row["is_disabled"])
    assert row["status"] == "unknown"
    assert bool(row["is_available"]) is False
    assert report.unknown_status == 1


def test_numeric_flags_are_accepted():
    row, _ = transform_one(is_disabled=1, is_reserved=0)

    assert row["status"] == "disabled"


@pytest.mark.parametrize("bike_id", [None, "", "   ", 42])
def test_vehicle_without_identifier_is_rejected(bike_id):
    frame, report = transform.transform_vehicles(
        [make_vehicle(bike_id=bike_id)], SNAPSHOT_AT
    )

    assert frame.empty
    assert report.rejected_missing_id == 1


@pytest.mark.parametrize(
    "position",
    [{"lat": None}, {"lon": "abc"}, {"lat": 0, "lon": 0}, {"lat": 45.76}],
)
def test_vehicle_with_invalid_position_is_rejected(position):
    frame, report = transform.transform_vehicles(
        [make_vehicle(**position)], SNAPSHOT_AT
    )

    assert frame.empty
    assert report.rejected_coordinates == 1


def test_duplicates_keep_most_recent_report():
    vehicles = [
        make_vehicle(current_fuel_percent=0.9, last_reported=seconds_ago(10)),
        make_vehicle(current_fuel_percent=0.1, last_reported=seconds_ago(500)),
        make_vehicle(current_fuel_percent=0.5, last_reported=None),
    ]

    frame, report = transform.transform_vehicles(vehicles, SNAPSHOT_AT)

    assert len(frame) == 1
    assert frame.iloc[0]["battery_pct"] == 90.0
    assert report.removed_duplicates == 2


@pytest.mark.parametrize("last_reported", [None, "abc", seconds_ago(-3600)])
def test_invalid_or_future_date_is_null_and_stale(last_reported):
    row, report = transform_one(last_reported=last_reported)

    assert pd.isna(row["last_reported_at"])
    assert bool(row["is_stale"]) is True
    assert report.stale == 1


def test_old_report_is_stale():
    row, _ = transform_one(last_reported=seconds_ago(3601))

    assert bool(row["is_stale"]) is True


def test_missing_vehicle_type_is_unknown():
    row, _ = transform_one(vehicle_type_id=None)

    assert row["vehicle_type_id"] == "unknown"


@pytest.mark.parametrize("vehicles", [[], ["not-a-vehicle", None]])
def test_no_usable_vehicle_returns_empty_frame(vehicles):
    frame, report = transform.transform_vehicles(vehicles, SNAPSHOT_AT)

    assert frame.empty
    assert list(frame.columns) == transform.OUTPUT_COLUMNS
    assert report.as_dict()["received"] == len(vehicles)
    assert report.rejected_missing_id == len(vehicles)


def test_weather_is_normalized_to_utc():
    payload = {
        "utc_offset_seconds": 3600,
        "current": {
            "time": "2026-12-04T11:00",
            "temperature_2m": 6.1,
            "relative_humidity_2m": 93,
            "precipitation": 0.0,
            "wind_speed_10m": 2.8,
        },
    }

    weather = transform.transform_weather(payload, SNAPSHOT_AT)

    assert weather["observed_at"] == SNAPSHOT_AT
    assert weather["temperature_c"] == 6.1
    assert weather["humidity_pct"] == 93.0


def test_weather_invalid_values_become_null():
    payload = {"current": {"time": "hier", "relative_humidity_2m": 140}}

    weather = transform.transform_weather(payload, SNAPSHOT_AT)

    assert weather["observed_at"] is None
    assert weather["humidity_pct"] is None
    assert weather["temperature_c"] is None


def test_missing_weather_returns_none():
    assert transform.transform_weather(None, SNAPSHOT_AT) is None
