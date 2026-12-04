"""Tests de l'application Streamlit, avec une API simulée."""
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from frontend import api_client, vehicle_map
from tests.unit.test_dashboard_views import HISTORY, VEHICLE

APP = str(Path(__file__).resolve().parents[2] / "frontend" / "app.py")


class FakeApi:
    def __init__(self):
        self.vehicles = [VEHICLE]
        self.history = HISTORY
        self.ingestion = {
            "snapshot_at": "2026-12-04T10:00:00Z",
            "vehicle_count": 1,
            "cassandra_status": "success",
        }
        self.down = set()
        self.requests = []

    def get(self, path, params=None):
        self.requests.append((path, params or {}))
        if path in self.down:
            raise api_client.ApiError("service indisponible", 503)
        if path == "/api/vehicles":
            return {"total": len(self.vehicles), "items": self.vehicles}
        if path == "/api/history":
            return self.history
        if path == "/api/ingestion/latest":
            if self.ingestion is None:
                raise api_client.ApiError("Aucune ingestion", 404)
            return self.ingestion
        return {
            "total_vehicles": len(self.vehicles),
            "available": 1,
            "disabled": 0,
            "reserved": 0,
            "critical_battery": 1,
            "low_battery": 0,
            "avg_battery_pct": 15.0,
            "avg_range_km": 12.0,
        }


@pytest.fixture
def api(monkeypatch):
    fake = FakeApi()
    monkeypatch.setattr(api_client, "get", fake.get)
    st.cache_data.clear()
    return fake


def run():
    app = AppTest.from_file(APP, default_timeout=60).run()
    assert not app.exception
    return app


def test_dashboard_shows_kpis_charts_and_ingestion(api):
    app = run()
    assert len(app.metric) == 8
    assert len(app.get("plotly_chart")) == 7
    assert any("04/12/2026 à 11:00:00" in c.value for c in app.caption)


def test_critical_shortcut_filters_the_api(api):
    app = run()
    api.requests.clear()
    app.sidebar.toggle(key="critical").set_value(True).run()
    assert ("/api/kpis", {"battery_below": 20}) in api.requests


def test_refresh_button_reloads_data(api):
    app = run()
    api.requests.clear()
    app.sidebar.button(key="refresh").click().run()
    assert any(path == "/api/vehicles" for path, _ in api.requests)


def test_selected_vehicle_details(api, monkeypatch):
    monkeypatch.setattr(vehicle_map, "selected_id", lambda event: "bike-001")
    app = run()
    assert any("bike-001" in m.value for m in app.markdown)


def test_selected_vehicle_filtered_out(api, monkeypatch):
    monkeypatch.setattr(vehicle_map, "selected_id", lambda event: "disparu")
    app = run()
    assert any("ne correspond plus" in i.value for i in app.info)


def test_custom_period(api):
    app = run()
    app.sidebar.selectbox(key="period").set_value("Personnalisée").run()
    assert not app.exception
    assert len(app.sidebar.date_input) == 1


def test_api_down(api):
    api.down = {"/api/vehicles", "/api/kpis", "/api/ingestion/latest"}
    app = run()
    assert "Données indisponibles" in app.error[0].value


def test_history_down_keeps_the_rest(api):
    api.down = {"/api/history"}
    app = run()
    assert len(app.get("plotly_chart")) == 4
    assert "Historique indisponible" in app.warning[0].value


def test_empty_data(api):
    api.vehicles, api.history, api.ingestion = [], [], None
    app = run()
    messages = " ".join(i.value for i in app.info)
    assert "lancez le pipeline" in messages
    assert "Aucun véhicule" in messages
    assert "Aucune donnée sur cette période" in messages


def test_cassandra_failure_is_reported(api):
    api.ingestion["cassandra_status"] = "failed"
    app = run()
    assert any("historisée" in w.value for w in app.warning)
