from __future__ import annotations

from dataclasses import dataclass
import json
import math
import re
import unicodedata

import numpy as np
import requests

from .config import Project
from .data import required_tiles
from .geometry import Geometry
from .osm import load_osm, parse_num, parse_osm
from .terrain import LocalTerrain


@dataclass(frozen=True)
class Candidate:
    osm_id: str
    name: str
    kind: str
    lat: float
    lon: float
    altitude: float | None
    height: float
    azimuth: float
    distance_m: float


def _normalized(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold())
                   if not unicodedata.combining(c))


def candidates(project: Project, elements: list[dict], query: str = "") -> list[Candidate]:
    geo = Geometry(project.observer, LocalTerrain(project.data.dem_dir))
    result = []
    seen = set()
    for element in elements:
        tags = element["tags"]
        name = tags.get("name", "").strip()
        if not name or _normalized(query) not in _normalized(name) or element["key"] in seen:
            continue
        az, distance = geo.bearing_and_distance(element["lat"], element["lon"])
        if not (project.observer.az_start <= az <= project.observer.az_end
                and 1 < distance <= project.observer.max_dist_m):
            continue
        elevation = parse_num(tags.get("ele", ""))
        height = parse_num(tags.get("height", ""))
        kind = "sommet" if tags.get("natural") == "peak" else "lieu"
        result.append(Candidate(element["key"], name, kind, element["lat"], element["lon"],
                                elevation if math.isfinite(elevation) else None,
                                max(0.0, height) if math.isfinite(height) else 0.0, az, distance))
        seen.add(element["key"])
    return sorted(result, key=lambda p: (p.name.casefold(), p.distance_m, p.osm_id))


def local_candidates(project: Project, query: str = "") -> list[Candidate]:
    return candidates(project, load_osm(project.data.peaks_file) + load_osm(project.data.near_file), query)


def search_online(project: Project, query: str) -> list[Candidate]:
    query = query.strip()
    if len(query) < 3:
        raise ValueError("Saisir au moins trois caracteres avant la recherche en ligne.")
    if "configurez votre contact" in project.data.user_agent:
        raise ValueError("Renseigner une identification et un contact OSM dans les donnees avant la recherche.")
    tiles = required_tiles(project)
    south = min(t[0] for t in tiles)
    west = min(t[1] for t in tiles)
    north = max(t[0] for t in tiles) + 1
    east = max(t[1] for t in tiles) + 1
    if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
        raise ValueError("Zone de recherche OSM hors limites geographiques.")
    pattern = json.dumps(re.escape(query), ensure_ascii=False)
    statement = (f'[out:json][timeout:60];nwr["name"~{pattern},i]'
                 f'({south},{west},{north},{east});out center tags;')
    with requests.Session() as session:
        session.headers["User-Agent"] = project.data.user_agent
        response = session.post(project.data.overpass_url, data={"data": statement}, timeout=(15, 90))
        response.raise_for_status()
        payload = response.json()
    return candidates(project, parse_osm(payload, "recherche Overpass"), query)


def estimate_visibility(project: Project, points: list[Candidate]) -> list[tuple[Candidate, bool]]:
    """Estimation de ligne de vue, basee sur le MNT et la hauteur disponible."""
    with LocalTerrain(project.data.dem_dir) as terrain:
        geo = Geometry(project.observer, terrain)
        results = []
        for point in points:
            lat, lon = point.lat, point.lon
            if point.kind == "sommet":
                lat, lon, ground, _ = geo.refine_summit(lat, lon, None, project.poster.peak_snap_radius_m)
                az, distance = geo.bearing_and_distance(lat, lon)
            else:
                ground = terrain.elevations([(lat, lon)])[0]
                az, distance = point.azimuth, point.distance_m
            distances = np.arange(project.observer.dist_step_m, distance, project.observer.dist_step_m)
            coords = [geo.destination_point(project.observer.lat, project.observer.lon, az, float(d))
                      for d in distances]
            elevations = terrain.elevations(coords)
            angles = [geo.elevation_angle_deg(elevation, float(d))
                      for elevation, d in zip(elevations, distances)]
            target = geo.elevation_angle_deg(ground + point.height, distance)
            results.append((point, not angles or target >= max(angles) - project.poster.hidden_tol_deg))
    return results


def select_candidate(project: Project, point: Candidate, tier: str) -> Project:
    raw = project.model_dump()
    if point.kind == "sommet":
        if any(p.name == point.name or p.osm_id == point.osm_id for p in project.landmarks.peaks):
            raise ValueError("Ce sommet ou un sommet de meme nom est deja selectionne.")
        raw["landmarks"]["peaks"].append(dict(name=point.name, tier=tier, altitude_hint_m=point.altitude,
                                              osm_id=point.osm_id, lat=point.lat, lon=point.lon,
                                              osm_alt_m=point.altitude, force_display=True))
        raw["landmarks"]["excluded_peaks"] = [name for name in project.landmarks.excluded_peaks
                                                 if _normalized(name) != _normalized(point.name)]
        if tier == "secondary":
            raw["poster"]["show_secondary"] = True
    else:
        if any(p.name == point.name and p.lat == point.lat and p.lon == point.lon for p in project.landmarks.near):
            raise ValueError("Ce lieu est deja selectionne.")
        raw["landmarks"]["near"].append(dict(name=point.name, lat=point.lat, lon=point.lon,
                                             h_m=point.height, ridge=False))
    return Project.model_validate(raw)


def reframe(project: Project, direction: float, width: float, distance_km: float) -> Project:
    raw = project.model_dump()
    distance_m = distance_km * 1000
    step = project.observer.dist_step_m
    if distance_m < step:
        raise ValueError(f"La portée doit atteindre au moins un pas radial ({step:g} m).")
    raw["observer"].update(az_start=direction - width / 2, az_end=direction + width / 2,
                           max_dist_m=distance_m)
    if distance_m != project.observer.max_dist_m:
        edges = [0.0]
        for edge in project.poster.layer_edges_km[1:]:
            if edge >= distance_km:
                break
            if (int(edges[-1] * 1000 / step) + 1) * step <= edge * 1000:
                edges.append(edge)
        if (int(edges[-1] * 1000 / step) + 1) * step > distance_m:
            edges.pop()
        edges.append(distance_km)
        raw["poster"]["layer_edges_km"] = edges
        raw["poster"]["accent_layers_km"] = [(lo, hi) for lo, hi in project.poster.accent_layers_km
                                                if lo in edges and hi in edges]
    return Project.model_validate(raw)
