"""Tests des endpoints, avec des dépôts simulés."""
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.repositories import StorageUnavailable

NOW = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
VEHICLE = {
    "bike_id": "bike-001",
    "vehicle_type_id": "dott_bicycle",
    "latitude": 48.8566,
    "longitude": 2.3522,
    "battery_pct": 15.0,
    "battery_level": "critical",
    "range_km": 12.0,
    "is_disabled": False,
    "is_reserved": False,
    "status": "available",
    "is_available": True,
    "last_reported_at": NOW,
    "is_stale": False,
    "snapshot_at": NOW,
}
METRICS = {
    "snapshot_at": NOW,
    "total_vehicles": 1,
    "available": 1,
    "disabled": 0,
    "reserved": 0,
    "critical_battery": 1,
    "low_battery": 0,
    "avg_battery_pct": 15.0,
    "avg_range_km": 12.0,
    "temperature_c": None,
}


class FakePostgres:
    def __init__(self, up=True, empty=False):
        self.up = up
        self.empty = empty
        self.received = None

    def ping(self):
        if not self.up:
            raise StorageUnavailable("PostgreSQL est indisponible.")

    def vehicles(self, query):
        self.ping()
        self.received = query
        return 1, [VEHICLE]

    def kpis(self, filters):
        self.received = filters
        kpis = {k: v for k, v in METRICS.items() if k not in ("snapshot_at", "temperature_c")}
        return {**kpis, "last_ingestion_at": NOW}

    def latest_ingestion(self):
        if self.empty:
            return None
        return {
            "snapshot_at": NOW, "vehicle_count": 1, "quality": {"received": 1},
            "cassandra_status": "success", "recorded_at": NOW,
        }


class FakeCassandra:
    def __init__(self, up=True):
        self.up = up
        self.received = None

    def ping(self):
        if not self.up:
            raise StorageUnavailable("Cassandra est indisponible.")

    def history(self, start, end):
        self.ping()
        self.received = (start, end)
        return [METRICS]


@pytest.fixture
def make_client():
    def build(postgres=None, cassandra=None):
        postgres = postgres or FakePostgres()
        cassandra = cassandra or FakeCassandra()
        main.app.dependency_overrides[main.get_postgres] = lambda: postgres
        main.app.dependency_overrides[main.get_cassandra] = lambda: cassandra
        return TestClient(main.app)

    yield build
    main.app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("postgres_up", "cassandra_up", "code", "status"),
    [
        (True, True, 200, "ok"),
        (True, False, 200, "degraded"),
        (False, True, 503, "unavailable"),
    ],
)
def test_health(make_client, postgres_up, cassandra_up, code, status):
    client = make_client(FakePostgres(postgres_up), FakeCassandra(cassandra_up))

    response = client.get("/api/health")

    assert response.status_code == code
    assert response.json()["status"] == status


def test_vehicles_with_filters(make_client):
    postgres = FakePostgres()

    response = make_client(postgres).get(
        "/api/vehicles?battery_below=20&available=true&limit=5"
    )

    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert postgres.received.battery_below == 20
    assert postgres.received.available is True
    assert postgres.received.limit == 5


@pytest.mark.parametrize(
    "query",
    [
        "battery_below=150",
        "limit=0",
        "status=inconnu",
        "min_range_km=10&max_range_km=5",
        "min_battery=50&battery_below=20",
    ],
)
def test_invalid_filters_are_rejected(make_client, query):
    assert make_client().get(f"/api/vehicles?{query}").status_code == 422


def test_kpis_with_filters(make_client):
    postgres = FakePostgres()

    response = make_client(postgres).get("/api/kpis?status=available")

    assert response.json()["critical_battery"] == 1
    assert postgres.received.status == "available"


def test_latest_ingestion(make_client):
    path = "/api/ingestion/latest"

    assert make_client().get(path).json()["cassandra_status"] == "success"
    assert make_client(FakePostgres(empty=True)).get(path).status_code == 404


def test_root_redirects_to_documentation(make_client):
    response = make_client().get("/", follow_redirects=False)

    assert response.status_code == 307
    assert response.headers["location"] == "/docs"


def test_only_expected_endpoints_are_exposed(make_client):
    paths = make_client().get("/openapi.json").json()["paths"]

    assert sorted(paths) == [
        "/api/health",
        "/api/history",
        "/api/ingestion/latest",
        "/api/kpis",
        "/api/vehicles",
    ]


def test_history_default_period_is_24_hours(make_client):
    cassandra = FakeCassandra()

    response = make_client(cassandra=cassandra).get("/api/history")

    start, end = cassandra.received
    assert response.status_code == 200
    assert end - start == main.DEFAULT_PERIOD


def test_history_dates_are_converted_to_utc(make_client):
    cassandra = FakeCassandra()

    make_client(cassandra=cassandra).get(
        "/api/history",
        params={"start": "2026-12-04T09:00:00", "end": "2026-12-04T12:00:00+01:00"},
    )

    assert cassandra.received == (NOW.replace(hour=9), NOW.replace(hour=11))


@pytest.mark.parametrize(
    "query",
    [
        "start=2026-12-05T00:00:00Z&end=2026-12-04T00:00:00Z",
        "start=2026-01-01T00:00:00Z&end=2026-12-04T00:00:00Z",
        "start=hier",
    ],
)
def test_history_invalid_period(make_client, query):
    assert make_client().get(f"/api/history?{query}").status_code == 422


@pytest.mark.parametrize(
    ("path", "postgres", "cassandra"),
    [
        ("/api/vehicles", FakePostgres(up=False), None),
        ("/api/history", None, FakeCassandra(up=False)),
    ],
)
def test_database_failure_returns_503(make_client, path, postgres, cassandra):
    response = make_client(postgres, cassandra).get(path)

    assert response.status_code == 503
    assert "indisponible" in response.json()["detail"]


def test_lifespan_closes_cassandra(monkeypatch):
    events = []
    monkeypatch.setattr(main, "load_dotenv", lambda: events.append("env"))
    monkeypatch.setattr(main.cassandra_repository, "close", lambda: events.append("close"))

    with TestClient(main.app):
        pass

    assert events == ["env", "close"]


def test_default_dependencies():
    assert main.get_postgres() is main.postgres_repository
    assert main.get_cassandra() is main.cassandra_repository
