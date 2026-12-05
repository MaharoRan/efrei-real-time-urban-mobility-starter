"""Tests de l'exposition Prometheus."""
import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.repositories import StorageUnavailable
from tests.unit.test_api import NOW, FakeCassandra, FakePostgres


@pytest.fixture
def scrape():
    def build(postgres=None, cassandra=None):
        main.app.dependency_overrides[main.get_postgres] = lambda: postgres or FakePostgres()
        main.app.dependency_overrides[main.get_cassandra] = lambda: cassandra or FakeCassandra()
        return TestClient(main.app)

    yield build
    main.app.dependency_overrides.clear()


def test_expose_les_bases_et_la_derniere_ingestion(scrape):
    body = scrape().get("/metrics").text
    assert 'mobility_dependency_up{dependency="postgres"} 1.0' in body
    assert 'mobility_dependency_up{dependency="cassandra"} 1.0' in body
    assert "mobility_last_ingestion_vehicles 1.0" in body
    assert "mobility_last_ingestion_cassandra_success 1.0" in body
    sample = next(l for l in body.splitlines() if l.startswith("mobility_last_ingestion_timestamp_seconds "))
    assert float(sample.split()[1]) == NOW.timestamp()


def test_signale_une_base_arretee(scrape):
    response = scrape(cassandra=FakeCassandra(up=False)).get("/metrics")
    assert response.status_code == 200
    assert 'mobility_dependency_up{dependency="cassandra"} 0.0' in response.text


def test_reste_disponible_sans_postgres(scrape):
    class Down(FakePostgres):
        def latest_ingestion(self):
            raise StorageUnavailable("PostgreSQL est indisponible.")

    response = scrape(postgres=Down(up=False)).get("/metrics")
    assert response.status_code == 200
    assert 'mobility_dependency_up{dependency="postgres"} 0.0' in response.text


def test_compte_les_requetes_par_route_et_code(scrape):
    client = scrape()
    client.get("/api/vehicles")
    client.get("/chemin-inconnu")
    body = client.get("/metrics").text
    assert 'http_requests_total{method="GET",path="/api/vehicles",status="200"}' in body
    assert 'http_requests_total{method="GET",path="unmatched",status="404"}' in body
    assert 'path="/metrics"' not in body
