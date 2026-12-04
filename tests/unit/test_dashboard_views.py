"""Tests de la préparation des données, des graphiques et de la carte."""
from datetime import date, datetime, timedelta, timezone

import pytest

from frontend import charts, vehicle_map, views

VEHICLE = {
    "bike_id": "bike-001",
    "vehicle_type_id": "dott_bicycle",
    "latitude": 48.8566,
    "longitude": 2.3522,
    "battery_pct": 15.0,
    "battery_level": "critical",
    "range_km": 12.0,
    "status": "available",
    "is_stale": False,
    "last_reported_at": "2026-12-04T10:00:00Z",
}
UNKNOWN_VEHICLE = {
    **VEHICLE,
    "bike_id": "bike-002",
    "battery_pct": None,
    "battery_level": "unknown",
    "range_km": None,
    "status": "unknown",
    "last_reported_at": None,
    "is_stale": True,
}
HISTORY = [
    {
        "snapshot_at": "2026-12-04T10:05:00Z",
        "avg_battery_pct": 50.0,
        "critical_battery": 3,
        "temperature_c": None,
    },
    {
        "snapshot_at": "2026-12-04T10:00:00.500000Z",
        "avg_battery_pct": 51.0,
        "critical_battery": 2,
        "temperature_c": 8.0,
    },
]


def test_no_filter_by_default():
    assert views.build_filters() == {}


def test_all_filters():
    filters = views.build_filters(
        False, (10, 80), (5, 40), "Non disponibles", "dott_scooter"
    )
    assert filters == {
        "min_battery": 10,
        "battery_below": 80,
        "min_range_km": 5,
        "max_range_km": 40,
        "available": False,
        "vehicle_type": "dott_scooter",
    }


def test_critical_shortcut_replaces_battery_slider():
    assert views.build_filters(True, (50, 90)) == {"battery_below": 20}


def test_equal_battery_bounds_stay_valid():
    assert views.build_filters(battery=(30, 30)) == {
        "min_battery": 30,
        "battery_below": 31,
    }


def test_preset_period():
    now = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
    assert views.preset_period("6 dernières heures", now) == (
        now - timedelta(hours=6),
        now,
    )


def test_custom_period_uses_paris_days():
    start, end = views.custom_period(date(2026, 12, 1), date(2026, 12, 2))
    assert start.isoformat() == "2026-12-01T00:00:00+01:00"
    assert end.isoformat() == "2026-12-02T23:59:59+01:00"


def test_longest_custom_period_is_accepted_by_the_api():
    # Octobre contient le passage à l'heure d'hiver.
    start, end = views.custom_period(date(2026, 10, 1), date(2026, 10, 31))
    assert end.astimezone(timezone.utc) - start.astimezone(timezone.utc) <= timedelta(
        days=31, hours=1
    )


@pytest.mark.parametrize(
    "first, last", [(date(2026, 12, 2), date(2026, 12, 1)), (date(2026, 1, 1), date(2026, 3, 1))]
)
def test_invalid_custom_period(first, last):
    with pytest.raises(ValueError):
        views.custom_period(first, last)


def test_formatting():
    assert views.format_datetime("2026-12-04T10:00:00Z") == "04/12/2026 à 11:00:00"
    assert views.format_datetime(None) == views.UNKNOWN
    assert views.format_number(12345) == "12 345"
    assert views.format_number(12.34, "km", 1) == "12,3 km"
    assert views.format_number(float("nan")) == views.UNKNOWN


def test_eight_kpi_tiles():
    kpis = dict.fromkeys(
        ["total_vehicles", "available", "disabled", "reserved", "critical_battery",
         "low_battery"], 1,
    )
    tiles = views.kpi_tiles({**kpis, "avg_battery_pct": 55.25, "avg_range_km": None})
    assert len(tiles) == 8
    assert tiles[-1][1] == views.UNKNOWN


def test_history_is_sorted_in_paris_time():
    frame = views.history_frame(HISTORY)
    assert frame["avg_battery_pct"].tolist() == [51.0, 50.0]
    assert frame["snapshot_at"].iloc[0].hour == 11


def test_types_and_details():
    assert views.vehicle_types([VEHICLE, UNKNOWN_VEHICLE]) == ["dott_bicycle"]
    details = dict(views.vehicle_details(UNKNOWN_VEHICLE))
    assert details["Batterie"] == views.UNKNOWN
    assert details["Donnée ancienne (> 1 h)"] == "Oui"
    assert dict(views.vehicle_details(VEHICLE))["Statut"] == "Disponible"


def test_fleet_charts_count_each_category():
    frame = views.vehicles_frame([VEHICLE, UNKNOWN_VEHICLE])
    assert list(charts.battery_levels(frame).data[0].y) == [1, 0, 0, 1]
    assert list(charts.statuses(frame).data[0].y) == [1, 0, 0, 1]
    assert list(charts.range_distribution(frame).data[0].x) == [12.0]
    assert list(charts.vehicle_types(frame).data[0].x) == [2]


@pytest.mark.parametrize(
    "build, expected",
    [
        (charts.battery_evolution, [51.0, 50.0]),
        (charts.critical_evolution, [2, 3]),
        (charts.temperature_evolution, [8.0]),
    ],
)
def test_history_charts(build, expected):
    values = build(views.history_frame(HISTORY)).data[0].y
    assert [v for v in values if v == v] == expected


def test_map_colors_follow_battery_level():
    records = vehicle_map.map_records(views.vehicles_frame([VEHICLE, UNKNOWN_VEHICLE]))
    assert records[0]["color"] == [220, 60, 61]
    assert records[0]["position"] == [2.3522, 48.8566]
    assert records[1]["battery"] == views.UNKNOWN
    deck = vehicle_map.build_map(views.vehicles_frame([VEHICLE]))
    assert vehicle_map.LAYER_ID in deck.to_json()


@pytest.mark.parametrize(
    "event, expected",
    [
        ({"selection": {"objects": {"vehicles": [{"bike_id": "a"}]}}}, "a"),
        ({"selection": {"objects": {}}}, None),
        (None, None),
    ],
)
def test_selected_vehicle(event, expected):
    assert vehicle_map.selected_id(event) == expected
