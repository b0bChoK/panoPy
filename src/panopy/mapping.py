from __future__ import annotations

import math
import json
from urllib.parse import quote

import pydeck as pdk

from .config import Project
from .geometry import Geometry
from .guide import Candidate
from .terrain import LocalTerrain


def map_deck(project: Project, point: Candidate | None = None, *, basemap: bool = False) -> pdk.Deck:
    geo = Geometry(project.observer, LocalTerrain(project.data.dem_dir))
    outline = [[lon, lat] for lat, lon in geo.sector_outline()]
    south, west, north, east = geo.view_bounds()
    layers = [
        pdk.Layer("PolygonLayer", id="view-sector", data=[{"polygon": outline}],
                  get_polygon="polygon", get_fill_color=[65, 130, 170, 60],
                  get_line_color=[65, 130, 170], stroked=True, line_width_min_pixels=2),
        pdk.Layer("PathLayer", id="distance-arcs",
                  data=[{"path": [[lon, lat] for lat, lon in geo.sector_outline(project.observer.max_dist_m * fraction)[1:-1]]}
                        for fraction in (0.25, 0.5, 0.75)],
                  get_path="path", get_color=[65, 130, 170, 180], width_min_pixels=1),
        pdk.Layer("ScatterplotLayer", id="observer",
                  data=[{"position": [project.observer.lon, project.observer.lat], "label": "Point de vue"}],
                  get_position="position", get_fill_color=[30, 90, 170], get_radius=80,
                  radius_min_pixels=5, pickable=True),
    ]
    latitude, longitude = (south + north) / 2, (west + east) / 2
    zoom = max(1, min(16, math.log2(180 / max(east - west, north - south))))
    if point:
        latitude, longitude, zoom = point.lat, point.lon, 11
        layers.append(pdk.Layer("ScatterplotLayer", id="selected-landmark",
                                data=[{"position": [point.lon, point.lat], "label": point.name}],
                                get_position="position", get_fill_color=[200, 70, 50], get_radius=100,
                                radius_min_pixels=7, pickable=True))
    # None selects Streamlit's online default; a data URL supplies a local style.
    local_style = {"version": 8, "sources": {}, "layers": [
        {"id": "background", "type": "background", "paint": {"background-color": "#f4f4f1"}}]}
    deck = pdk.Deck(layers=layers, initial_view_state=pdk.ViewState(latitude=latitude, longitude=longitude, zoom=zoom),
                    map_style="light" if basemap else "data:application/json," + quote(json.dumps(local_style)),
                    map_provider="carto" if basemap else "mapbox",
                    tooltip={"text": "{label}"})
    deck.mapbox_key = deck.google_maps_key = deck.carto_key = None
    return deck
