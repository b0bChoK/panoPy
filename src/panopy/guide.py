from __future__ import annotations

from dataclasses import dataclass
import json
import math
import re
import unicodedata

import numpy as np

from .config import Project
from .data import required_tiles
from .geometry import Geometry
from .network import Session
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


def local_search(project: Project, query: str = "") -> tuple[list[Candidate], list[str]]:
    elements, missing = [], []
    for path in (project.data.peaks_file, project.data.near_file):
        if path.exists():
            elements.extend(load_osm(path))
        else:
            missing.append(str(path))
    return candidates(project, elements, query), missing


def contact_parts(agent: str) -> tuple[str, str]:
    application, separator, contact = agent.partition(" (")
    if "configurez votre contact" in agent:
        return application.strip(), ""
    return application.strip(), contact.removesuffix(")") if separator else ""


def contact_agent(application: str, contact: str) -> str:
    application, contact = application.strip(), contact.strip()
    if not application or not contact or any(c in application + contact for c in "\r\n()"):
        raise ValueError("Renseigner un nom de projet et un contact, sans parentheses ni retour a la ligne.")
    return f"{application} ({contact})"


def aligned_details(project: Project, details: list[dict]) -> list[dict]:
    aligned = []
    for section in ("peaks", "near", "fixed"):
        for index, point in enumerate(getattr(project.landmarks, section)):
            matches = [item for item in details if item["name"] == point.name
                       and (point.lat is None or (point.lat == item["lat"] and point.lon == item["lon"]))]
            if len(matches) == 1:
                aligned.append(dict(matches[0], key=f"{section}:{index}"))
    excluded = {_normalized(name) for name in project.landmarks.excluded_peaks}
    selected = {_normalized(point.name) for point in project.landmarks.peaks}
    if project.poster.max_auto:
        aligned.extend(item for item in details if item["key"].startswith("auto:")
                       and _normalized(item["name"]) not in excluded | selected)
    return aligned


def landmark_rows(project: Project, details: list[dict]) -> list[dict]:
    metadata = {item["key"]: item for item in details}
    rows = []
    for section in ("peaks", "near", "fixed"):
        for index, point in enumerate(getattr(project.landmarks, section)):
            key = f"{section}:{index}"
            item = metadata.get(key, {})
            category = ("Sommet" if section == "peaks" else "Lieu" if section == "near"
                        else {"ski": "Station de ski", "site": "Site", "place": "Lieu"}[point.tier])
            enabled = point.enabled and (section != "peaks" or point.tier != "secondary" or project.poster.show_secondary)
            rows.append(dict(key=key, enabled=enabled, name=point.name, category=category,
                             importance=("Principal" if point.tier == "primary" else "Secondaire")
                             if section == "peaks" else "Non applicable", source="Selection utilisateur",
                             status=_status(project, item, enabled),
                             distance_km=item.get("distance_m", 0) / 1000 if item else None,
                             azimuth=item.get("azimuth")))
    selected_names = {_normalized(p.name) for p in project.landmarks.peaks}
    for item in details:
        if item["key"].startswith("auto:") and _normalized(item["name"]) not in selected_names:
            rows.append(dict(key=item["key"], enabled=True, name=item["name"], category="Sommet",
                             importance="Secondaire", source="Automatique", status=_status(project, item, True),
                             distance_km=item["distance_m"] / 1000, azimuth=item["azimuth"]))
    return rows


def _status(project: Project, item: dict, enabled: bool) -> str:
    if not enabled:
        return "Masque par votre choix"
    if not item:
        return "A verifier au prochain apercu"
    if not project.observer.az_start <= item["azimuth"] <= project.observer.az_end:
        return "Hors du cadrage"
    return "Masque par le relief (estime)" if item.get("hidden") else "Visibilite estimee"


def apply_landmark_rows(project: Project, rows: list[dict], details: list[dict]) -> Project:
    originals = {r["key"]: r for r in landmark_rows(project, details)}
    metadata = {item["key"]: item for item in details}
    raw = project.model_dump()
    result = {"peaks": [], "near": [], "fixed": []}
    secondary_hidden = set()
    excluded = set(project.landmarks.excluded_peaks)
    keys = [row["key"] for row in rows]
    if len(set(keys)) != len(keys) or set(keys) - set(originals):
        raise ValueError("Lignes de reperes invalides. Actualisez le tableau.")
    for key, old in originals.items():
        if key not in keys and old["category"] == "Sommet":
            excluded.add(old["name"])
    for row in rows:
        old = originals[row["key"]]
        if row["category"] not in ("Sommet", "Lieu", "Site", "Station de ski"):
            raise ValueError("Categorie de repere inconnue.")
        automatic = row["key"].startswith("auto:")
        changed = any(row[k] != old[k] for k in ("enabled", "category", "importance"))
        if automatic and not changed:
            continue
        section, index = row["key"].split(":", 1)
        point = {} if automatic else raw["landmarks"][section][int(index)].copy()
        old_category, category = old["category"], row["category"]
        if category == "Sommet" and row["importance"] not in ("Principal", "Secondaire"):
            raise ValueError(f"{old['name']} : choisir Principal ou Secondaire pour un sommet.")
        same_type = not automatic and category == old_category
        if same_type:
            if changed:
                point["enabled"] = bool(row["enabled"])
            if section == "peaks":
                point["tier"] = "primary" if row["importance"] == "Principal" else "secondary"
            target = section
        else:
            item = metadata.get(row["key"], {})
            lat, lon = point.get("lat"), point.get("lon")
            altitude = point.get("alt_m", point.get("osm_alt_m", point.get("altitude_hint_m")))
            if item:
                lat, lon, altitude = item["lat"], item["lon"], item["altitude"]
                if "alt_m" in point:
                    altitude = point["alt_m"]
            if lat is None or lon is None or altitude is None:
                raise ValueError(f"{old['name']} : generer un apercu complet pour resoudre sa position et son altitude "
                                 "avant de changer de categorie.")
            base = dict(name=old["name"], enabled=bool(row["enabled"]), lat=lat, lon=lon)
            if category == "Sommet":
                target = "peaks"
                point = dict(**base, tier="primary" if row["importance"] == "Principal" else "secondary",
                             altitude_hint_m=altitude, osm_alt_m=altitude,
                             osm_id=item.get("osm_id", point.get("osm_id")), force_display=True)
            elif category == "Lieu":
                target = "fixed"
                point = dict(**base, alt_m=altitude, tier="place")
            else:
                target = "fixed"
                point = dict(**base, alt_m=altitude, tier="ski" if category == "Station de ski" else "site")
        result[target].append(point)
        if old_category == "Sommet" and (category != "Sommet" or (old["enabled"] and not row["enabled"])):
            excluded.add(old["name"])
        elif category == "Sommet" and row["enabled"] and changed:
            excluded = {name for name in excluded if _normalized(name) != _normalized(old["name"])}
        if target == "peaks" and point["tier"] == "secondary" and row["enabled"]:
            raw["poster"]["show_secondary"] = True
        if target == "peaks" and point["tier"] == "secondary" and not row["enabled"]:
            secondary_hidden.add(point["name"])
    if not project.poster.show_secondary and raw["poster"]["show_secondary"]:
        for point in result["peaks"]:
            if point["name"] in secondary_hidden:
                point["enabled"] = False
    names = {point["name"] for point in result["peaks"]}
    raw["landmarks"].update(**result, excluded_peaks=sorted(excluded),
                            nudge_deg={name: value for name, value in raw["landmarks"]["nudge_deg"].items() if name in names})
    return Project.model_validate(raw)


def duplicate_format(project: Project, source: str, name: str, width: float, height: float) -> Project:
    name = name.strip()
    if not name or name in project.formats:
        raise ValueError("Choisir un nom de format nouveau et non vide.")
    raw = project.model_dump()
    layout = raw["formats"][source].copy()
    layout["poster_cm"] = (width, height)
    raw["formats"][name] = layout
    return Project.model_validate(raw)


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
    with Session() as session:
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
