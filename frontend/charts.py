"""Les 7 graphiques du tableau de bord."""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from frontend.views import BATTERY_COLORS, BATTERY_LABELS, STATUS_LABELS

SERIES_COLOR = "#257de0"
HEIGHT = 320
VEHICLES = "Véhicules"


def _layout(figure: go.Figure, title: str, x: str = "", y: str = "") -> go.Figure:
    figure.update_layout(
        title=title,
        height=HEIGHT,
        margin={"l": 10, "r": 10, "t": 50, "b": 10},
        xaxis_title=x,
        yaxis_title=y,
        showlegend=False,
        bargap=0.15,
    )
    return figure


def _counts_bar(
    series: pd.Series, labels: dict[str, str], colors: list[str] | str, title: str
) -> go.Figure:
    """Barres comptant chaque catégorie, y compris les catégories vides."""
    counts = series.value_counts().reindex(list(labels), fill_value=0)
    figure = go.Figure(
        go.Bar(
            x=list(labels.values()),
            y=counts.tolist(),
            marker_color=colors,
            text=counts.tolist(),
            textposition="auto",
        )
    )
    return _layout(figure, title, y=VEHICLES)


def battery_levels(vehicles: pd.DataFrame) -> go.Figure:
    colors = [BATTERY_COLORS[level] for level in BATTERY_LABELS]
    return _counts_bar(
        vehicles["battery_level"], BATTERY_LABELS, colors, "Niveaux de batterie"
    )


def statuses(vehicles: pd.DataFrame) -> go.Figure:
    return _counts_bar(
        vehicles["status"], STATUS_LABELS, SERIES_COLOR, "Répartition des statuts"
    )


def range_distribution(vehicles: pd.DataFrame) -> go.Figure:
    figure = go.Figure(
        go.Histogram(
            x=vehicles["range_km"].dropna().tolist(),
            xbins={"start": 0, "size": 5},
            marker_color=SERIES_COLOR,
            hovertemplate="%{x} km : %{y} véhicules<extra></extra>",
        )
    )
    return _layout(figure, "Distribution des autonomies", "Autonomie (km)", VEHICLES)


def vehicle_types(vehicles: pd.DataFrame) -> go.Figure:
    counts = vehicles["vehicle_type_id"].value_counts().sort_values()
    figure = go.Figure(
        go.Bar(
            x=counts.tolist(),
            y=counts.index.tolist(),
            orientation="h",
            marker_color=SERIES_COLOR,
            text=counts.tolist(),
            textposition="auto",
        )
    )
    return _layout(figure, "Types de véhicules", VEHICLES)


def _evolution(history: pd.DataFrame, column: str, title: str, y: str) -> go.Figure:
    figure = go.Figure(
        go.Scatter(
            x=history["snapshot_at"],
            y=history[column],
            # Les marqueurs rendent visible un historique réduit à quelques points.
            mode="lines+markers" if len(history) < 50 else "lines",
            line={"color": SERIES_COLOR, "width": 2},
            marker={"size": 8},
            hovertemplate="%{x|%d/%m %H:%M} : %{y}<extra></extra>",
        )
    )
    figure.update_layout(hovermode="x unified")
    # Format numérique : les noms de mois de Plotly seraient en anglais.
    figure.update_xaxes(tickformat="%H:%M\n%d/%m")
    return _layout(figure, title, "Heure de Paris", y)


def battery_evolution(history: pd.DataFrame) -> go.Figure:
    return _evolution(history, "avg_battery_pct", "Évolution de la batterie moyenne", "%")


def critical_evolution(history: pd.DataFrame) -> go.Figure:
    return _evolution(
        history, "critical_battery", "Évolution des véhicules critiques", VEHICLES
    )


def temperature_evolution(history: pd.DataFrame) -> go.Figure:
    return _evolution(history, "temperature_c", "Évolution de la température", "°C")
