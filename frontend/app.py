"""Tableau de bord métier.

    streamlit run frontend/app.py

L'adresse de l'API se règle avec la variable d'environnement API_URL.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

# « streamlit run » n'ajoute que le dossier du script au chemin d'import.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st  # noqa: E402

from frontend import api_client, charts, vehicle_map, views  # noqa: E402

# Légèrement inférieur au plus court intervalle d'actualisation.
CACHE_SECONDS = 25
REFRESH_INTERVALS = {"30 secondes": 30, "1 minute": 60, "5 minutes": 300}


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def load_vehicles(filters: dict[str, Any]) -> list[dict]:
    return api_client.vehicles(filters)


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def load_history(period: str, custom: tuple[datetime, datetime] | None) -> list[dict]:
    start, end = custom or views.preset_period(period)
    return api_client.history(start, end)


def type_options() -> list[str]:
    try:
        return views.vehicle_types(load_vehicles({}))
    except api_client.ApiError:
        return []  # l'erreur est affichée dans la page principale


def sidebar_filters() -> dict[str, Any]:
    st.sidebar.header("Filtres")
    critical_only = st.sidebar.toggle("🔴 Batterie < 20 % uniquement", key="critical")
    battery = st.sidebar.slider(
        "Batterie (%)", 0, 100, (0, 100), key="battery", disabled=critical_only
    )
    range_km = st.sidebar.slider(
        "Autonomie (km)", 0, views.MAX_RANGE_KM, (0, views.MAX_RANGE_KM), key="range"
    )
    availability = st.sidebar.selectbox(
        "Disponibilité",
        list(views.AVAILABILITY),
        key="availability",
        help="Disponible = ni désactivé ni réservé. Ce n'est pas une garantie "
        "commerciale.",
    )
    vehicle_type = st.sidebar.selectbox(
        "Type de véhicule", ["Tous", *type_options()], key="vehicle_type"
    )
    return views.build_filters(
        critical_only,
        battery,
        range_km,
        availability,
        None if vehicle_type == "Tous" else vehicle_type,
    )


def sidebar_period() -> tuple[str, tuple[datetime, datetime] | None]:
    st.sidebar.header("Historique")
    options = [*views.PERIODS, views.CUSTOM_PERIOD]
    period = st.sidebar.selectbox("Période", options, index=2, key="period")
    if period != views.CUSTOM_PERIOD:
        return period, None
    today = datetime.now(views.PARIS).date()
    dates = st.sidebar.date_input(
        "Dates", (today - timedelta(days=1), today), key="dates"
    )
    if len(dates) != 2:
        st.sidebar.info("Choisissez une date de début et une date de fin.")
        st.stop()
    try:
        return period, views.custom_period(*dates)
    except ValueError as exc:
        st.sidebar.error(str(exc))
        st.stop()


def sidebar_refresh() -> int | None:
    st.sidebar.header("Actualisation")
    if st.sidebar.button("🔄 Actualiser maintenant", key="refresh"):
        st.cache_data.clear()
    automatic = st.sidebar.toggle("Actualisation automatique", True, key="auto")
    interval = st.sidebar.selectbox(
        "Intervalle",
        list(REFRESH_INTERVALS),
        index=1,
        key="interval",
        disabled=not automatic,
    )
    return REFRESH_INTERVALS[interval] if automatic else None


def show_ingestion() -> None:
    ingestion = api_client.latest_ingestion()
    if ingestion is None:
        st.info("Aucune collecte enregistrée : lancez le pipeline.")
        return
    st.caption(
        f"Dernière ingestion : **{views.format_datetime(ingestion['snapshot_at'])}** "
        f"(heure de Paris) · {views.format_number(ingestion['vehicle_count'])} "
        "véhicules collectés"
    )
    if ingestion["cassandra_status"] == "failed":
        st.warning("La dernière collecte n'a pas pu être historisée dans Cassandra.")


def show_kpis(filters: dict[str, Any]) -> None:
    tiles = views.kpi_tiles(api_client.kpis(filters))
    for row in (tiles[:4], tiles[4:]):
        for column, (label, value) in zip(st.columns(4), row):
            column.metric(label, value, border=True)


def show_map(items: list[dict]) -> None:
    st.subheader("Carte des véhicules")
    st.markdown(
        "🔴 Critique (< 20 %) · 🟠 Faible (20 à < 40 %) · 🟢 Correct (≥ 40 %) · "
        "⚪ Inconnu"
    )
    map_column, detail_column = st.columns([3, 1])
    with map_column:
        event = st.pydeck_chart(
            vehicle_map.build_map(views.vehicles_frame(items)),
            on_select="rerun",
            selection_mode="single-object",
            key="map",
            height=520,
        )
    clicked = vehicle_map.selected_id(event)
    if clicked:
        # Mémorisé pour que la fiche survive à l'actualisation des données.
        st.session_state["selected_bike"] = clicked
    with detail_column:
        show_details(items, st.session_state.get("selected_bike"))


def show_details(items: list[dict], bike_id: str | None) -> None:
    st.markdown("**Fiche du véhicule**")
    if bike_id is None:
        st.info("Cliquez sur un point de la carte.")
        return
    vehicle = next((item for item in items if item["bike_id"] == bike_id), None)
    if vehicle is None:
        st.info("Le véhicule sélectionné ne correspond plus aux filtres.")
        return
    for label, value in views.vehicle_details(vehicle):
        st.markdown(f"{label} : **{value}**")


def show_charts(builders: list, frame: Any) -> None:
    columns = st.columns(2)
    for index, build in enumerate(builders):
        with columns[index % 2]:
            st.plotly_chart(build(frame), key=build.__name__)


def show_fleet(items: list[dict]) -> None:
    st.subheader("État actuel de la flotte")
    frame = views.vehicles_frame(items)
    show_charts(
        [
            charts.battery_levels,
            charts.range_distribution,
            charts.statuses,
            charts.vehicle_types,
        ],
        frame,
    )
    with st.expander("Liste des véhicules filtrés"):
        st.dataframe(frame.sort_values("battery_pct"), hide_index=True)


def show_history(period: str, custom: tuple[datetime, datetime] | None) -> None:
    st.subheader("Historique")
    st.caption("L'historique porte sur toute la flotte : seule la période le filtre.")
    try:
        points = load_history(period, custom)
    except api_client.ApiError as exc:
        # Une panne de Cassandra ne doit pas masquer le reste du tableau de bord.
        st.warning(f"Historique indisponible : {exc}")
        return
    if not points:
        st.info("Aucune donnée sur cette période.")
        return
    show_charts(
        [
            charts.battery_evolution,
            charts.critical_evolution,
            charts.temperature_evolution,
        ],
        views.history_frame(points),
    )


def show_dashboard(
    filters: dict[str, Any], period: str, custom: tuple[datetime, datetime] | None
) -> None:
    try:
        show_ingestion()
        show_kpis(filters)
        items = load_vehicles(filters)
    except api_client.ApiError as exc:
        st.error(f"Données indisponibles : {exc}")
        return
    if items:
        show_map(items)
        show_fleet(items)
    else:
        st.info("Aucun véhicule ne correspond aux filtres.")
    show_history(period, custom)


def main() -> None:
    st.set_page_config(page_title="Mobilité urbaine – Paris", page_icon="🛴", layout="wide")
    st.title("🛴 Mobilité urbaine à Paris")
    filters = sidebar_filters()
    period, custom = sidebar_period()
    interval = sidebar_refresh()
    # Seul ce fragment est réexécuté à chaque actualisation automatique.
    st.fragment(show_dashboard, run_every=interval)(filters, period, custom)


if __name__ == "__main__":
    main()
