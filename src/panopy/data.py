from __future__ import annotations

import json
import math
from pathlib import Path
import time

import requests
import rasterio

from .config import Project
from .geometry import Geometry
from .osm import load_osm
from .terrain import LocalTerrain, TerrainError


def required_tiles(project: Project) -> list[tuple[int, int]]:
    """Enveloppe conservative du secteur, avec marge pour le recalage des cretes."""
    obs = project.observer
    geo = Geometry(obs, LocalTerrain(project.data.dem_dir))
    # Les courbes de grand cercle peuvent avoir un extremum entre leurs extremites.
    # Une maille <= 1 km et sa marge garantissent une enveloppe conservative.
    margin_m = max(800.0, project.poster.peak_snap_radius_m) + 1500.0
    az_count = max(2, math.ceil(math.radians(obs.az_end - obs.az_start) * obs.max_dist_m / 1000) + 1)
    dist_count = max(1, math.ceil(obs.max_dist_m / 1000))
    points = [(obs.lat, obs.lon)]
    for i in range(az_count):
        az = obs.az_start + (obs.az_end - obs.az_start) * i / (az_count - 1)
        for j in range(1, dist_count + 1):
            points.append(geo.destination_point(obs.lat, obs.lon, az, obs.max_dist_m * j / dist_count))
    points += [(p.lat, p.lon) for p in project.landmarks.near if p.lat is not None]
    if project.data.near_file.exists():
        near = {p["key"]: p for p in load_osm(project.data.near_file)}
        points += [(near[p.osm_id]["lat"], near[p.osm_id]["lon"]) for p in project.landmarks.near
                   if p.osm_id in near]
    lat_pad = math.degrees(margin_m / obs.earth_radius_m)
    south = min(p[0] for p in points) - lat_pad
    north = max(p[0] for p in points) + lat_pad
    if south <= -89 or north >= 89:
        raise ValueError("couverture polaire non prise en charge")
    lon_pad = lat_pad / math.cos(math.radians(max(abs(south), abs(north))))
    west = min(p[1] for p in points) - lon_pad
    east = max(p[1] for p in points) + lon_pad
    if west < -180 or east > 180:
        raise ValueError("couverture traversant l'antimeridien non prise en charge")
    tiles = set()
    for lat, lon in points:
        for tile_lat in range(math.floor(lat - lat_pad), math.floor(lat + lat_pad) + 1):
            for tile_lon in range(math.floor(lon - lon_pad), math.floor(lon + lon_pad) + 1):
                tiles.add((tile_lat, tile_lon))
    return sorted(tiles)


def tile_name(lat: int, lon: int) -> str:
    return (f"Copernicus_DSM_COG_10_{'N' if lat >= 0 else 'S'}{abs(lat):02d}_00_"
            f"{'E' if lon >= 0 else 'W'}{abs(lon):03d}_00_DEM")


def check_dem(project: Project) -> list[Path]:
    directory = project.data.dem_dir
    files = sorted(directory.glob("*.tif"))
    if not files:
        raise FileNotFoundError(f"Aucune tuile .tif dans {directory}")
    bounds = []
    for path in files:
        with rasterio.open(path) as src:
            if src.crs != rasterio.crs.CRS.from_epsg(4326):
                raise TerrainError(f"{path} : MNT attendu en EPSG:4326")
            # Les tuiles Copernicus sont decalees d'un demi-pixel autour des degres entiers.
            bounds.append((src.bounds, abs(src.res[0]), abs(src.res[1])))
    missing = []
    for lat, lon in required_tiles(project):
        # Une couverture GeoTIFF equivalente est acceptee, sans imposer les noms Copernicus.
        if not any(b.left <= lon + dx and b.bottom <= lat + dy
                   and b.right >= lon + 1 - dx and b.top >= lat + 1 - dy for b, dx, dy in bounds):
            missing.append(tile_name(lat, lon))
    if missing:
        raise TerrainError("Couverture MNT incomplete (enveloppe conservative) : " + ", ".join(missing))
    return files


def validate_data(project: Project) -> None:
    files = check_dem(project)
    peaks = load_osm(project.data.peaks_file)
    near = load_osm(project.data.near_file)
    keys = {p["key"] for p in near}
    for poi in project.landmarks.near:
        if poi.enabled and poi.osm_id is not None and poi.osm_id not in keys:
            raise ValueError(f"{poi.name} : {poi.osm_id} absent de {project.data.near_file}")
    print(f"Donnees valides : {len(files)} tuiles, {len(peaks)} sommets OSM, {len(near)} objets proches.")
    if not project.data.fonts_dir.is_dir():
        print(f"AVERTISSEMENT : {project.data.fonts_dir} absent, polices systeme utilisees (rendu different possible).")


def _download_tile(session: requests.Session, path: Path, url: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".part")
    try:
        with session.get(url, stream=True, timeout=(15, 180)) as response:
            response.raise_for_status()
            with temporary.open("wb") as target:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    target.write(chunk)
        with rasterio.open(temporary) as src:
            if src.crs != rasterio.crs.CRS.from_epsg(4326) or src.count < 1:
                raise TerrainError(f"{url} : GeoTIFF invalide")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _download_osm(session: requests.Session, project: Project, kind: str, path: Path) -> None:
    bbox = project.data.peaks_bbox if kind == "peaks" else project.data.near_bbox
    bb = ",".join(f"{n:g}" for n in bbox)
    if kind == "peaks":
        query = f'[out:json][timeout:90];node["natural"="peak"]["name"]({bb});out;'
    else:
        query = f'''[out:json][timeout:60];(
          nwr["man_made"="water_tower"]({bb});
          nwr["man_made"="storage_tank"]["content"="water"]({bb});
          nwr["man_made"="tower"]["tower:type"~"water"]({bb});
          nwr["amenity"="place_of_worship"]({bb});
          nwr["building"~"^(church|chapel)$"]({bb});
        );out center tags;'''
    response = session.post(project.data.overpass_url, data={"data": query}, timeout=(15, 120))
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("elements"), list) or payload.get("remark"):
        raise ValueError(f"Reponse Overpass invalide : {payload.get('remark') if isinstance(payload, dict) else 'objet attendu'}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".part")
    try:
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        load_osm(temporary)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def fetch_data(project: Project, selection: str, overwrite: bool = False) -> None:
    from .network import Session
    kinds = ("dem", "peaks", "near") if selection == "all" else (selection,)
    osm_targets = [(kind, project.data.peaks_file if kind == "peaks" else project.data.near_file)
                   for kind in kinds if kind != "dem"]
    if any(overwrite or not path.exists() for _, path in osm_targets):
        if "configurez votre contact" in project.data.user_agent:
            raise ValueError("Renseigner data.user_agent avec un contact avant de telecharger OSM.")
    with Session() as session:
        session.headers["User-Agent"] = project.data.user_agent
        downloaded_osm = False
        for kind, path in osm_targets:
            if path.exists() and not overwrite:
                print(f"Deja present : {path}")
                continue
            if downloaded_osm:
                time.sleep(30)
            print(f"Telechargement : {path}")
            _download_osm(session, project, kind, path)
            downloaded_osm = True
        if "dem" in kinds:
            for lat, lon in required_tiles(project):
                name = tile_name(lat, lon)
                path = project.data.dem_dir / f"{name}.tif"
                if path.exists() and not overwrite:
                    print(f"Deja present : {path}")
                    continue
                print(f"Telechargement : {path}")
                _download_tile(session, path, f"https://copernicus-dem-30m.s3.amazonaws.com/{name}/{name}.tif")
