"""Tests du client de l'API utilisé par le dashboard."""
from datetime import datetime, timezone

import pytest
import requests

from frontend import api_client


class FakeResponse:
    def __init__(self, payload=None, status=200, invalid=False):
        self.payload = payload
        self.status_code = status
        self.ok = status < 400
        self.invalid = invalid

    def json(self):
        if self.invalid:
            raise ValueError("JSON invalide")
        return self.payload


@pytest.fixture
def calls(monkeypatch):
    """Remplace requests.get ; les réponses sont consommées dans l'ordre."""
    recorded = {"requests": [], "responses": []}

    def fake_get(url, params=None, timeout=None):
        recorded["requests"].append((url, params))
        response = recorded["responses"].pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(api_client.requests, "get", fake_get)
    monkeypatch.setenv("API_URL", "http://api:8000/")
    return recorded


def test_default_url(monkeypatch):
    monkeypatch.delenv("API_URL", raising=False)
    assert api_client.api_url() == api_client.DEFAULT_API_URL


def test_vehicles_are_read_page_by_page(calls):
    calls["responses"] = [
        FakeResponse({"total": 3, "items": [{"bike_id": "a"}, {"bike_id": "b"}]}),
        FakeResponse({"total": 3, "items": [{"bike_id": "c"}]}),
    ]
    items = api_client.vehicles({"battery_below": 20})
    assert [item["bike_id"] for item in items] == ["a", "b", "c"]
    url, params = calls["requests"][1]
    assert url == "http://api:8000/api/vehicles"
    assert params == {"battery_below": 20, "limit": api_client.PAGE_SIZE, "offset": 2}


def test_vehicles_stops_on_empty_page(calls):
    calls["responses"] = [FakeResponse({"total": 5, "items": []})]
    assert api_client.vehicles({}) == []


def test_kpis_and_history_send_parameters(calls):
    calls["responses"] = [FakeResponse({"total_vehicles": 0}), FakeResponse([])]
    api_client.kpis({"available": True})
    moment = datetime(2026, 12, 4, tzinfo=timezone.utc)
    api_client.history(moment, moment)
    assert calls["requests"][0][1] == {"available": True}
    assert calls["requests"][1][1]["start"] == "2026-12-04T00:00:00+00:00"


@pytest.mark.parametrize(
    "response, message, status",
    [
        (requests.ConnectionError(), "injoignable", None),
        (FakeResponse({"detail": "Cassandra est indisponible."}, 503), "Cassandra", 503),
        (FakeResponse(status=500, invalid=True), "HTTP 500", 500),
        (FakeResponse(invalid=True), "illisible", None),
    ],
)
def test_errors(calls, response, message, status):
    calls["responses"] = [response]
    with pytest.raises(api_client.ApiError, match=message) as error:
        api_client.get("/api/kpis")
    assert error.value.status == status


def test_latest_ingestion(calls):
    calls["responses"] = [
        FakeResponse({"vehicle_count": 1}),
        FakeResponse({"detail": "Aucune"}, 404),
        FakeResponse({"detail": "Panne"}, 503),
    ]
    assert api_client.latest_ingestion() == {"vehicle_count": 1}
    assert api_client.latest_ingestion() is None
    with pytest.raises(api_client.ApiError):
        api_client.latest_ingestion()
