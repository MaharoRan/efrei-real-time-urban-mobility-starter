"""Tests des cas d'erreur des clients Dott et Open-Meteo."""
import pytest
import requests

from starter.api import dott_api, weather_api


class FakeResponse:
    def __init__(self, payload=None, invalid=False):
        self.payload = payload
        self.invalid = invalid

    def raise_for_status(self):
        pass

    def json(self):
        if self.invalid:
            raise ValueError("JSON invalide")
        return self.payload


def answer(monkeypatch, module, response):
    """Fait répondre requests.get par la réponse ou l'erreur donnée."""

    def fake_get(*args, **kwargs):
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(module.requests, "get", fake_get)


@pytest.mark.parametrize(
    "response, message",
    [
        (requests.ConnectionError("coupure"), "Impossible de récupérer"),
        (FakeResponse(invalid=True), "JSON valide"),
        (FakeResponse([]), "inattendu"),
    ],
)
def test_dott_download_errors(monkeypatch, response, message):
    answer(monkeypatch, dott_api, response)
    with pytest.raises(dott_api.GBFSError, match=message):
        dott_api.discover_feeds()


def test_unknown_feed(monkeypatch):
    monkeypatch.setattr(dott_api, "discover_feeds", lambda: {})
    with pytest.raises(dott_api.GBFSError, match="introuvable"):
        dott_api.get_feed("free_bike_status")


@pytest.mark.parametrize(
    "read, key",
    [
        (dott_api.get_station_information, "stations"),
        (dott_api.get_station_status, "stations"),
    ],
)
def test_stations(monkeypatch, read, key):
    monkeypatch.setattr(dott_api, "get_feed", lambda name: {"data": {key: [{"id": 1}]}})
    assert read() == [{"id": 1}]


@pytest.mark.parametrize(
    "read, key",
    [
        (dott_api.get_vehicles, "bikes"),
        (dott_api.get_station_information, "stations"),
        (dott_api.get_station_status, "stations"),
    ],
)
def test_invalid_lists(monkeypatch, read, key):
    monkeypatch.setattr(dott_api, "get_feed", lambda name: {"data": {key: "invalide"}})
    with pytest.raises(dott_api.GBFSError, match=key):
        read()


@pytest.mark.parametrize(
    "response, message",
    [
        (requests.Timeout("trop long"), "Impossible de récupérer"),
        (FakeResponse(invalid=True), "JSON valide"),
    ],
)
def test_weather_errors(monkeypatch, response, message):
    answer(monkeypatch, weather_api, response)
    with pytest.raises(weather_api.WeatherAPIError, match=message):
        weather_api.get_current_weather()
