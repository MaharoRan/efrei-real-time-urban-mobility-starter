"""Tests du chargement, avec des bases simulées."""
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone

import pytest
from cassandra.query import UNSET_VALUE

from data_pipeline import load
from data_pipeline.run import Snapshot
from data_pipeline.transform import transform_vehicles, transform_weather

SNAPSHOT_AT = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
POSITION = {"lat": 48.8566, "lon": 2.3522, "is_disabled": False, "is_reserved": False}


def make_snapshot(weather=True):
    vehicles, report = transform_vehicles(
        [
            {**POSITION, "bike_id": "a", "current_fuel_percent": 0.1,
             "current_range_meters": 10000, "last_reported": SNAPSHOT_AT.timestamp()},
            {**POSITION, "bike_id": "b", "is_disabled": True},
        ],
        SNAPSHOT_AT,
    )
    payload = {"current": {"temperature_2m": 6.0}} if weather else None
    return Snapshot(
        SNAPSHOT_AT, vehicles, transform_weather(payload, SNAPSHOT_AT), report
    )


class FakeConnection:
    def __init__(self):
        self.queries = []

    def transaction(self):
        return nullcontext()

    def cursor(self):
        return nullcontext(self)

    def execute(self, query, parameters=None):
        self.queries.append((query, parameters))

    def executemany(self, query, rows):
        self.queries.append((query, rows))

    def find(self, text):
        return [parameters for query, parameters in self.queries if text in query]


class FakeSession:
    def __init__(self):
        self.executed = []

    def prepare(self, query):
        return query

    def execute(self, query, parameters):
        self.executed.append((query, parameters))


@pytest.fixture
def history(monkeypatch):
    written = []
    monkeypatch.setattr(
        load,
        "execute_concurrent_with_args",
        lambda session, query, rows, concurrency: written.extend(rows),
    )
    return written


def test_to_records_uses_native_types_and_none():
    first, second = load.to_records(make_snapshot().vehicles)

    assert type(first["battery_pct"]) is float
    assert type(first["last_reported_at"]) is datetime
    assert first["is_disabled"] is False
    assert second["battery_pct"] is None
    assert second["last_reported_at"] is None


def test_compute_metrics():
    metrics = load.compute_metrics(make_snapshot())

    assert metrics["total_vehicles"] == 2
    assert metrics["available"] == 1
    assert metrics["disabled"] == 1
    assert metrics["critical_battery"] == 1
    assert metrics["avg_battery_pct"] == 10.0
    assert metrics["temperature_c"] == 6.0
    assert metrics["day"] == SNAPSHOT_AT.date()


def test_compute_metrics_without_measures_or_weather():
    snapshot = make_snapshot(weather=False)
    unmeasured = snapshot.vehicles.iloc[[1]]

    metrics = load.compute_metrics(
        Snapshot(SNAPSHOT_AT, unmeasured, None, snapshot.report)
    )

    assert metrics["avg_battery_pct"] is None
    assert metrics["temperature_c"] is None


def test_load_snapshot_writes_both_databases(history):
    connection, session = FakeConnection(), FakeSession()

    load.load_snapshot(
        make_snapshot(), lambda: nullcontext(connection), lambda: nullcontext(session)
    )

    assert len(connection.find("INSERT INTO vehicles_current")[0]) == 2
    assert connection.find("INSERT INTO weather_observations")
    assert connection.find("UPDATE ingestions")[0][0] == "success"
    assert len(history) == 2
    assert UNSET_VALUE in history[1]
    assert "snapshot_metrics" in session.executed[0][0]


def test_load_snapshot_without_weather(history):
    connection = FakeConnection()

    load.load_snapshot(
        make_snapshot(weather=False),
        lambda: nullcontext(connection),
        lambda: nullcontext(FakeSession()),
    )

    assert not connection.find("INSERT INTO weather_observations")


def test_load_snapshot_records_cassandra_failure():
    connection = FakeConnection()

    @contextmanager
    def unreachable():
        raise ConnectionError("Cassandra injoignable")
        yield

    snapshot = make_snapshot()

    def connect():
        return nullcontext(connection)

    with pytest.raises(ConnectionError):
        load.load_snapshot(snapshot, connect, unreachable)

    status, error, _ = connection.find("UPDATE ingestions")[0]
    assert status == "failed"
    assert "injoignable" in error


def test_connect_postgres_reads_environment(monkeypatch):
    received = {}
    monkeypatch.setenv("POSTGRES_PASSWORD", "secret-de-test")
    monkeypatch.setenv("POSTGRES_HOST", "db")
    monkeypatch.setattr(load.psycopg, "connect", lambda **kw: received.update(kw))

    load.connect_postgres()

    assert received["host"] == "db"
    assert received["password"] == "secret-de-test"


def test_connect_cassandra_always_shuts_down(monkeypatch):
    events = []

    class FakeCluster:
        def __init__(self, **options):
            events.append(options["contact_points"])

        def connect(self):
            return "session"

        def shutdown(self):
            events.append("shutdown")

    monkeypatch.setenv("CASSANDRA_HOSTS", "n1,n2")
    monkeypatch.setattr(load, "Cluster", FakeCluster)

    with load.connect_cassandra() as session:
        assert session == "session"

    assert events == [["n1", "n2"], "shutdown"]


@pytest.mark.parametrize(
    ("value", "policy"),
    [("true", load.WhiteListRoundRobinPolicy), ("false", load.TokenAwarePolicy)],
)
def test_routing_policy(monkeypatch, value, policy):
    monkeypatch.setenv("CASSANDRA_CONTACT_POINTS_ONLY", value)

    assert isinstance(load._routing_policy(["127.0.0.1"]), policy)
