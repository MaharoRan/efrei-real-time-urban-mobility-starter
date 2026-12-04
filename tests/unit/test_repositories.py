"""Tests des requêtes de lecture, avec des connexions simulées."""
from collections import namedtuple
from contextlib import contextmanager, nullcontext
from datetime import date, datetime, timezone

import psycopg
import pytest

from backend import repositories
from backend.schemas import VehicleFilters, VehicleQuery

NOW = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)


class FakeConnection:
    def __init__(self, *results):
        self.results = list(results)
        self.queries = []

    def cursor(self, row_factory=None):
        return nullcontext(self)

    def execute(self, query, parameters):
        self.queries.append((query, parameters))

    def fetchall(self):
        return self.results.pop(0)


def postgres_with(*results):
    connection = FakeConnection(*results)
    return repositories.PostgresRepository(lambda: nullcontext(connection)), connection


def test_build_where_without_filter():
    assert repositories.build_where(VehicleFilters()) == ("", [])


def test_build_where_binds_values():
    filters = VehicleFilters(
        battery_below=20, available=False, vehicle_type="'; DROP TABLE x; --"
    )

    clause, values = repositories.build_where(filters)

    assert clause == (
        " WHERE battery_pct < %s AND is_available = %s AND vehicle_type_id = %s"
    )
    assert values == [20, False, "'; DROP TABLE x; --"]


def test_vehicles_returns_total_and_page():
    repository, connection = postgres_with([{"n": 42}], [{"bike_id": "a"}])

    total, rows = repository.vehicles(VehicleQuery(status="available", limit=1, offset=3))

    assert (total, rows) == (42, [{"bike_id": "a"}])
    assert connection.queries[1][1] == ["available", 1, 3]


def test_kpis_and_latest_ingestion():
    repository, _ = postgres_with([{"total_vehicles": 3}], [{"vehicle_count": 3}], [], [])

    assert repository.kpis(VehicleFilters()) == {"total_vehicles": 3}
    assert repository.latest_ingestion() == {"vehicle_count": 3}
    assert repository.latest_ingestion() is None
    repository.ping()


@pytest.mark.parametrize("error", [psycopg.OperationalError, KeyError])
def test_postgres_failure(error):
    def broken():
        raise error("panne")

    repository = repositories.PostgresRepository(broken)

    with pytest.raises(repositories.StorageUnavailable):
        repository.ping()


def test_days_between_spans_midnight():
    start = datetime(2026, 12, 3, 23, 0, tzinfo=timezone.utc)

    assert repositories.days_between(start, NOW) == [date(2026, 12, 3), date(2026, 12, 4)]


class FakeSession:
    def __init__(self, *results):
        self.results = list(results)
        self.queries = []

    def execute(self, query, parameters):
        self.queries.append((query, parameters))
        return self.results.pop(0)


def cassandra_with(session):
    events = []

    @contextmanager
    def connect():
        events.append("open")
        yield session
        events.append("close")

    return repositories.CassandraRepository(connect), events


Row = namedtuple("Row", ["snapshot_at"])


def test_history_is_sorted_and_utc():
    session = FakeSession(
        [Row(datetime(2026, 12, 3, 23, 30))],
        [Row(datetime(2026, 12, 4, 9, 0)), Row(datetime(2026, 12, 4, 8, 0))],
    )
    repository, events = cassandra_with(session)

    rows = repository.history(datetime(2026, 12, 3, 23, 0, tzinfo=timezone.utc), NOW)

    assert [row["snapshot_at"].hour for row in rows] == [23, 8, 9]
    assert rows[0]["snapshot_at"].tzinfo == timezone.utc
    assert events == ["open"]
    repository.close()
    repository.close()
    assert events == ["open", "close"]


def test_cassandra_failure_can_be_retried():
    attempts = []

    @contextmanager
    def connect():
        attempts.append(1)
        if len(attempts) == 1:
            raise ConnectionError("injoignable")
        yield FakeSession([])

    repository = repositories.CassandraRepository(connect)

    with pytest.raises(repositories.StorageUnavailable):
        repository.ping()
    repository.ping()
    assert len(attempts) == 2
