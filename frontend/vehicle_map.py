"""Carte de Paris : un point par véhicule, coloré selon sa batterie."""
from __future__ import annotations

from typing import Any

import pandas as pd
import pydeck as pdk

from frontend.views import BATTERY_COLORS, BATTERY_LABELS, format_number

LAYER_ID = "vehicles"
PARIS_VIEW = {"latitude": 48.8566, "longitude": 2.3522, "zoom": 11.3}


def rgb(color: str) -> list[int]:
    return [int(color[i : i + 2], 16) for i in (1, 3, 5)]


def map_records(vehicles: pd.DataFrame) -> list[dict[str, Any]]:
    """Données de la carte, limitées aux champs nécessaires et sérialisables."""
    return [
        {
            "bike_id": row.bike_id,
            "position": [row.longitude, row.latitude],
            "color": rgb(BATTERY_COLORS[row.battery_level]),
            "battery": format_number(row.battery_pct, "%", 1),
            "level": BATTERY_LABELS[row.battery_level],
        }
        for row in vehicles.itertuples(index=False)
    ]


def build_map(vehicles: pd.DataFrame) -> pdk.Deck:
    layer = pdk.Layer(
        "ScatterplotLayer",
        id=LAYER_ID,
        data=map_records(vehicles),
        get_position="position",
        get_fill_color="color",
        get_radius=20,
        radius_min_pixels=3,
        radius_max_pixels=12,
        pickable=True,
        auto_highlight=True,
    )
    return pdk.Deck(
        layers=[layer],
        initial_view_state=pdk.ViewState(**PARIS_VIEW),
        map_style=None,  # fond de carte adapté au thème de Streamlit
        tooltip={"text": "{bike_id}\nBatterie : {battery}\n{level}"},
    )


def selected_id(event: Any) -> str | None:
    """Identifiant du véhicule cliqué, d'après l'événement de sélection."""
    try:
        return event["selection"]["objects"][LAYER_ID][0]["bike_id"]
    except (KeyError, IndexError, TypeError):
        return None
