from __future__ import annotations

from dataclasses import dataclass, replace
import math
import unicodedata
from pathlib import Path
from threading import Lock
from time import monotonic, sleep
from typing import Callable

import numpy as np
import requests

from .config import Project
from .geometry import Geometry
from .network import Session
from .osm import _key, _same_key, load_osm, parse_num, parse_osm, save_osm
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
    description: str = ""
    in_view: bool = True
    altitude_source: str = "OSM"


def _normalized(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold())
                   if not unicodedata.combining(c))


def object_kind(tags: dict) -> tuple[str, str]:
    if tags.get("natural") == "peak":
        return "sommet", "Sommet"
    if tags.get("leisure") == "winter_sports" or tags.get("landuse") == "winter_sports" or tags.get("site") == "piste":
        return "ski", "Station de ski"
    if tags.get("man_made") in ("water_tower", "storage_tank") or "water" in tags.get("tower:type", ""):
        return "lieu", "Chateau d'eau / reservoir"
    if tags.get("amenity") == "place_of_worship" or tags.get("building") in ("church", "chapel"):
        return "lieu", "Eglise / lieu de culte"
    if "place" in tags:
        return "lieu", "Ville / village / lieu-dit"
    if "tourism" in tags or "historic" in tags:
        return "site", "Site remarquable"
    return "lieu", "Lieu"


def candidates(project: Project, elements: list[dict], query: str = "", *,
               include_unnamed: bool = False, within_view: bool = True) -> list[Candidate]:
    geo = Geometry(project.observer, LocalTerrain(project.data.dem_dir))
    result = []
    seen = set()
    for element in elements:
        tags = element["tags"]
        name = tags.get("name", "").strip()
        kind, description = object_kind(tags)
        if not name and include_unnamed:
            name = f"{description} ({element['key']})"
        names = [name, *(tags.get(k, "") for k in ("alt_name", "short_name", "name:fr"))]
        if not name or not any(_normalized(query.strip()) in _normalized(n) for n in names) or element["key"] in seen:
            continue
        az, distance = geo.bearing_and_distance(element["lat"], element["lon"])
        in_view = project.observer.az_start <= az <= project.observer.az_end and 1 < distance <= project.observer.max_dist_m
        if within_view and not in_view:
            continue
        elevation = parse_num(tags.get("ele", ""))
        height = parse_num(tags.get("height", ""))
        result.append(Candidate(element["key"], name, kind, element["lat"], element["lon"],
                                elevation if math.isfinite(elevation) else None,
                                max(0.0, height) if math.isfinite(height) else 0.0, az, distance,
                                description, in_view))
        seen.add(element["key"])
    return sorted(result, key=lambda p: (p.name.casefold(), p.distance_m, p.osm_id))


def local_candidates(project: Project, query: str = "") -> list[Candidate]:
    return candidates(project, load_osm(project.data.peaks_file) + load_osm(project.data.near_file), query)


def places_cache(project: Project) -> Path:
    return project.data.near_file.with_name("places_cache.json")


def local_search(project: Project, query: str = "", *, include_unnamed: bool = False,
                 within_view: bool = True) -> tuple[list[Candidate], list[str]]:
    elements, missing = [], []
    for path in (project.data.peaks_file, project.data.near_file):
        if path.exists():
            elements.extend(load_osm(path))
        else:
            missing.append(str(path))
    cached = places_cache(project)
    if cached.exists():
        elements.extend(load_osm(cached))
    return candidates(project, elements, query, include_unnamed=include_unnamed, within_view=within_view), missing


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


GEOCODER_LOCK = Lock()
LAST_GEOCODER_REQUEST = 0.0


def _geocoder_response(session: Session, url: str, params: dict):
    global LAST_GEOCODER_REQUEST
    for attempt in range(2):
        with GEOCODER_LOCK:
            sleep(max(0, 1.1 - (monotonic() - LAST_GEOCODER_REQUEST)))
            LAST_GEOCODER_REQUEST = monotonic()
            try:
                response = session.get(url, params=params, timeout=(10, 25))
            except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
                if isinstance(exc, requests.exceptions.SSLError):
                    raise
                if attempt:
                    raise requests.exceptions.ConnectionError(
                        "Le service de recherche OSM ne repond pas apres deux tentatives. "
                        "Reessayez plus tard ; les donnees locales restent utilisables."
                    ) from exc
                continue
            if response.status_code in (429, 502, 503, 504):
                if not attempt and response.status_code != 429:
                    continue
                raise requests.exceptions.HTTPError(
                    f"Recherche OSM temporairement indisponible (HTTP {response.status_code}). "
                    "Reessayez plus tard ou utilisez les donnees locales.", response=response)
            response.raise_for_status()
            return response.json()
    raise RuntimeError("Tentatives de geocodage terminees sans reponse.")


def geocoder_elements(payload) -> list[dict]:
    if not isinstance(payload, list):
        raise ValueError("Reponse Nominatim invalide : liste de lieux attendue.")
    elements = []
    for place in payload:
        if not isinstance(place, dict):
            raise ValueError("Reponse Nominatim invalide : objet lieu attendu.")
        names, extras = place.get("namedetails", {}), place.get("extratags", {})
        if (not isinstance(names, dict) or not isinstance(extras, dict)
                or not all(isinstance(k, str) and isinstance(v, str) for k, v in [*names.items(), *extras.items()])):
            raise ValueError("Reponse Nominatim invalide : noms ou tags invalides.")
        category, kind = place.get("category", place.get("class")), place.get("type")
        display = place.get("display_name", "")
        if not isinstance(display, str):
            raise ValueError("Reponse Nominatim invalide : nom affiche invalide.")
        name = place.get("name") or names.get("name") or display.split(",")[0]
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Reponse Nominatim invalide : nom absent ou invalide.")
        try:
            if isinstance(place.get("lat"), bool) or isinstance(place.get("lon"), bool):
                raise ValueError("Coordonnees booleennes")
            lat, lon = float(place["lat"]), float(place["lon"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Reponse Nominatim invalide : coordonnees absentes ou invalides.") from exc
        tags = dict(extras, **names)
        tags["name"] = name
        if isinstance(category, str) and isinstance(kind, str):
            tags[category] = kind
        elements.append(dict(type=place.get("osm_type"), id=place.get("osm_id"), lat=lat, lon=lon, tags=tags))
    parse_osm({"elements": elements}, "Nominatim")
    return elements


def search_online(project: Project, query: str) -> list[Candidate]:
    query = query.strip()
    if len(query) < 3:
        raise ValueError("Saisir au moins trois caracteres avant la recherche en ligne.")
    if "configurez votre contact" in project.data.user_agent:
        raise ValueError("Renseigner une identification et un contact OSM dans les donnees avant la recherche.")
    geo = Geometry(project.observer, LocalTerrain(project.data.dem_dir))
    south, west, north, east = geo.view_bounds()
    params = dict(q=query, format="jsonv2", limit=20, bounded=1,
                  viewbox=f"{west},{north},{east},{south}", namedetails=1, extratags=1,
                  **{"accept-language": "fr"})
    with Session() as session:
        session.headers["User-Agent"] = project.data.user_agent
        payload = _geocoder_response(session, project.data.geocoder_url, params)
    elements = geocoder_elements(payload)
    found = candidates(project, parse_osm({"elements": elements}, "Nominatim"))
    cache_path = places_cache(project)
    with GEOCODER_LOCK:
        previous = load_osm(cache_path) if cache_path.exists() else []
        merged = {p["key"]: dict(type=p["key"].split("/")[0], id=int(p["key"].split("/")[1]),
                                 lat=p["lat"], lon=p["lon"], tags=p["tags"]) for p in previous}
        allowed = {point.osm_id for point in found}
        merged.update({f"{p['type']}/{p['id']}": p for p in elements if f"{p['type']}/{p['id']}" in allowed})
        save_osm(cache_path, {"elements": list(merged.values())})
    return found


def estimate_visibility(project: Project, points: list[Candidate],
                        progress: Callable[[int, int], None] | None = None) -> list[tuple[Candidate, bool]]:
    """Estimation de ligne de vue, basee sur le MNT et la hauteur disponible."""
    with LocalTerrain(project.data.dem_dir) as terrain:
        geo = Geometry(project.observer, terrain)
        results = []
        for index, point in enumerate(points):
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
            if point.altitude is None:
                point = replace(point, altitude=float(ground), altitude_source="MNT")
            results.append((point, not angles or target >= max(angles) - project.poster.hidden_tol_deg))
            if progress and ((index + 1) % 50 == 0 or index + 1 == len(points)):
                progress(index + 1, len(points))
    return results


def selected_peak_positions(project: Project, points: list[Candidate], details: list[dict]) -> list[tuple[str, float]]:
    geo = Geometry(project.observer, LocalTerrain(project.data.dem_dir))
    positions = []
    for peak in project.landmarks.peaks:
        if not peak.enabled or peak.tier == "secondary" and not project.poster.show_secondary:
            continue
        if peak.lat is not None:
            az, _ = geo.bearing_and_distance(peak.lat, peak.lon)
        else:
            matched = next((d for d in details if d["name"] == peak.name), None)
            if matched:
                positions.append((peak.name, matched["azimuth"]))
                continue
            matching = [p for p in points if p.kind == "sommet" and
                        (p.osm_id == peak.osm_id if peak.osm_id else _same_key(_key(peak.name), _key(p.name)))]
            if not matching:
                continue
            matching.sort(key=lambda p: abs(p.altitude - peak.altitude_hint_m) if
                          p.altitude is not None and peak.altitude_hint_m is not None else float("inf"))
            az = matching[0].azimuth
        positions.append((peak.name, az + project.landmarks.nudge_deg.get(peak.name, 0)))
    return positions


def candidate_rows(points: list[tuple[Candidate, bool | None]], selected: list[tuple[str, float]]) -> list[dict]:
    rows = []
    for point, visible in points:
        nearest = min(selected, key=lambda p: abs(p[1] - point.azimuth)) if selected else None
        rows.append(dict(osm_id=point.osm_id, name=point.name, kind=point.description or point.kind,
                         altitude=point.altitude, altitude_source=point.altitude_source if point.altitude is not None else "",
                         lat=point.lat, lon=point.lon, distance_km=point.distance_m / 1000, azimuth=point.azimuth,
                         in_view=point.in_view, visibility="Non estimee" if visible is None else
                         "Visible (estime)" if visible else "Masque (estime)",
                         nearest=nearest[0] if nearest else "", gap=abs(nearest[1] - point.azimuth) if nearest else None))
    return rows


def reproject_candidate(project: Project, point: Candidate) -> Candidate:
    geo = Geometry(project.observer, LocalTerrain(project.data.dem_dir))
    az, distance = geo.bearing_and_distance(point.lat, point.lon)
    in_view = project.observer.az_start <= az <= project.observer.az_end and 1 < distance <= project.observer.max_dist_m
    return replace(point, azimuth=az, distance_m=distance, in_view=in_view)


def select_candidate(project: Project, point: Candidate, tier: str) -> Project:
    point = reproject_candidate(project, point)
    if not point.in_view:
        raise ValueError("Cet element est hors du cadrage : ajuster le point de vue ou la portee avant de l'ajouter.")
    raw = project.model_dump()
    if point.kind == "sommet":
        if any(p.name == point.name or p.osm_id == point.osm_id for p in project.landmarks.peaks):
            raise ValueError("Ce sommet ou un sommet de meme nom est deja selectionne.")
        raw["landmarks"]["peaks"].append(dict(name=point.name, tier=tier, altitude_hint_m=point.altitude,
                                              osm_id=point.osm_id, lat=point.lat, lon=point.lon,
                                              osm_alt_m=point.altitude if point.altitude_source == "OSM" else None,
                                              force_display=True))
        raw["landmarks"]["excluded_peaks"] = [name for name in project.landmarks.excluded_peaks
                                                 if _normalized(name) != _normalized(point.name)]
        if tier == "secondary":
            raw["poster"]["show_secondary"] = True
    elif point.kind in ("ski", "site"):
        if any(p.name == point.name and p.lat == point.lat and p.lon == point.lon for p in project.landmarks.fixed):
            raise ValueError("Ce site est deja selectionne.")
        altitude = point.altitude
        if altitude is None:
            with LocalTerrain(project.data.dem_dir) as terrain:
                altitude = float(terrain.elevations([(point.lat, point.lon)])[0])
        raw["landmarks"]["fixed"].append(dict(name=point.name, lat=point.lat, lon=point.lon,
                                               alt_m=altitude + point.height, tier=point.kind))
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
