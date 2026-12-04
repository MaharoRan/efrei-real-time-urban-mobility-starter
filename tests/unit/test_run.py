"""Tests de l'orchestration du pipeline."""
from datetime import datetime, timezone

import pytest

from data_pipeline import run
from data_pipeline.extract import RawSnapshot

SNAPSHOT_AT = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
VEHICLE = {"bike_id": "bike-001", "lat": 48.8566, "lon": 2.3522}


class StopLoop(Exception):
    """Interrompt la boucle infinie pendant les tests."""


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch):
    monkeypatch.setattr(run, "load_dotenv", lambda: None)
    monkeypatch.delenv("COLLECT_INTERVAL_SECONDS", raising=False)
    monkeypatch.delenv("LOG_LEVEL", raising=False)


def use_vehicles(monkeypatch, vehicles):
    monkeypatch.setattr(
        run,
        "extract_snapshot",
        lambda: RawSnapshot(SNAPSHOT_AT, vehicles, None),
    )


def test_run_once_loads_clean_snapshot(monkeypatch):
    use_vehicles(monkeypatch, [VEHICLE])
    loaded = []

    snapshot = run.run_once(loaded.append)

    assert loaded == [snapshot]
    assert snapshot.snapshot_at == SNAPSHOT_AT
    assert len(snapshot.vehicles) == 1
    assert snapshot.weather is None
    assert snapshot.report.kept == 1


def test_run_once_never_loads_empty_snapshot(monkeypatch):
    use_vehicles(monkeypatch, [])
    loaded = []

    with pytest.raises(ValueError):
        run.run_once(loaded.append)
    assert loaded == []


def test_run_forever_survives_a_failed_collection(monkeypatch):
    use_vehicles(monkeypatch, [VEHICLE])
    attempts = []
    pauses = []

    def unstable_load(snapshot):
        attempts.append(snapshot)
        if len(attempts) == 1:
            raise ConnectionError("base indisponible")

    def sleep(seconds):
        pauses.append(seconds)
        if len(pauses) == 2:
            raise StopLoop

    with pytest.raises(StopLoop):
        run.run_forever(300, unstable_load, sleep)

    assert len(attempts) == 2
    assert all(0 <= pause <= 300 for pause in pauses)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, 300), ("600", 600), ("5", 60), ("abc", 300)],
)
def test_read_interval(monkeypatch, value, expected):
    if value is not None:
        monkeypatch.setenv("COLLECT_INTERVAL_SECONDS", value)

    assert run.read_interval() == expected


@pytest.mark.parametrize(("vehicles", "code"), [([VEHICLE], 0), ([], 1)])
def test_main_once_exit_code(monkeypatch, vehicles, code):
    use_vehicles(monkeypatch, vehicles)

    assert run.main(["--once", "--dry-run"]) == code


def test_main_loads_into_databases_by_default(monkeypatch):
    use_vehicles(monkeypatch, [VEHICLE])
    loaded = []
    monkeypatch.setattr(run, "load_snapshot", loaded.append)

    assert run.main(["--once"]) == 0
    assert len(loaded) == 1


def test_main_stops_cleanly_on_interrupt(monkeypatch):
    def interrupted(interval, load):
        raise KeyboardInterrupt

    monkeypatch.setattr(run, "run_forever", interrupted)

    assert run.main([]) == 0
