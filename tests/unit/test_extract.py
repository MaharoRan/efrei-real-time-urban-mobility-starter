"""Tests de la collecte : nouvelles tentatives et indisponibilités."""
import pytest

from data_pipeline import extract
from starter.api.dott_api import GBFSError
from starter.api.weather_api import WeatherAPIError


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(extract.time, "sleep", lambda seconds: None)


def failing_action(failures, error=GBFSError):
    calls = []

    def action(*args):
        calls.append(args)
        if len(calls) <= failures:
            raise error("indisponible")
        return "ok"

    return action, calls


def test_with_retry_succeeds_after_failures():
    action, calls = failing_action(2)

    assert extract.with_retry(action, GBFSError) == "ok"
    assert len(calls) == 3


def test_with_retry_raises_after_last_attempt():
    action, calls = failing_action(10)

    with pytest.raises(GBFSError):
        extract.with_retry(action, GBFSError)
    assert len(calls) == extract.MAX_ATTEMPTS


def test_extract_snapshot_collects_both_sources(monkeypatch):
    received = []
    monkeypatch.setenv("WEATHER_LATITUDE", "48.9")
    monkeypatch.setenv("WEATHER_LONGITUDE", "2.4")
    monkeypatch.setattr(extract, "get_vehicles", lambda: [{"bike_id": "a"}])
    monkeypatch.setattr(
        extract,
        "get_current_weather",
        lambda lat, lon: received.append((lat, lon)) or {"current": {}},
    )

    snapshot = extract.extract_snapshot()

    assert snapshot.vehicles == [{"bike_id": "a"}]
    assert snapshot.weather == {"current": {}}
    assert snapshot.snapshot_at.tzinfo is not None
    assert received == [(48.9, 2.4)]


def test_extract_snapshot_continues_without_weather(monkeypatch):
    weather, _ = failing_action(10, WeatherAPIError)
    monkeypatch.setattr(extract, "get_vehicles", lambda: [])
    monkeypatch.setattr(extract, "get_current_weather", weather)

    assert extract.extract_snapshot().weather is None


def test_extract_snapshot_fails_without_vehicles(monkeypatch):
    vehicles, _ = failing_action(10)
    monkeypatch.setattr(extract, "get_vehicles", vehicles)

    with pytest.raises(GBFSError):
        extract.extract_snapshot()
