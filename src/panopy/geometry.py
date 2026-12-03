from __future__ import annotations

import math
import numpy as np
from scipy.signal import find_peaks

from .config import Observer
from .terrain import LocalTerrain


class Geometry:
    def __init__(self, observer: Observer, terrain: LocalTerrain):
        self.observer = observer
        self.terrain = terrain

    def destination_point(self, lat_deg, lon_deg, bearing_deg, dist_m):
        r = self.observer.earth_radius_m
        lat1, lon1, brng = map(math.radians, (lat_deg, lon_deg, bearing_deg))
        ad = dist_m / r
        lat2 = math.asin(math.sin(lat1) * math.cos(ad) + math.cos(lat1) * math.sin(ad) * math.cos(brng))
        lon2 = lon1 + math.atan2(math.sin(brng) * math.sin(ad) * math.cos(lat1),
                                 math.cos(ad) - math.sin(lat1) * math.sin(lat2))
        return math.degrees(lat2), math.degrees(lon2)

    def bearing_and_distance(self, lat2_deg, lon2_deg):
        """Azimut (°) et distance (m) de l'observateur vers (lat2, lon2)."""
        OBS = self.observer.model_dump()
        r = OBS["earth_radius_m"]
        lat1, lon1, lat2, lon2 = map(math.radians, (OBS["lat"], OBS["lon"], lat2_deg, lon2_deg))
        dlon = lon2 - lon1
        x = math.sin(dlon) * math.cos(lat2)
        y = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlon)
        az = (math.degrees(math.atan2(x, y)) + 360.0) % 360.0
        a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
        return az, 2.0 * r * math.asin(min(1.0, math.sqrt(a)))

    def elevation_angle_deg(self, target_alt_m, dist_m):
        OBS = self.observer.model_dump()
        if dist_m <= 1.0:
            return 0.0
        drop = (1.0 - OBS["refraction_k"]) * dist_m**2 / (2.0 * OBS["earth_radius_m"])
        return math.degrees(math.atan2((target_alt_m - drop) - OBS["alt_m"], dist_m))

    def sector_outline(self, distance_m=None):
        distance = self.observer.max_dist_m if distance_m is None else distance_m
        angles = np.linspace(self.observer.az_start, self.observer.az_end,
                             max(2, math.ceil(self.observer.az_end - self.observer.az_start) + 1))
        origin = (self.observer.lat, self.observer.lon)
        return [origin, *[self.destination_point(*origin, float(a), distance) for a in angles], origin]

    def view_bounds(self):
        points = [p for distance in np.linspace(0, self.observer.max_dist_m, 33)
                  for p in self.sector_outline(float(distance))]
        pad = math.degrees(1000 / self.observer.earth_radius_m)
        south, north = min(p[0] for p in points) - pad, max(p[0] for p in points) + pad
        if south <= -89 or north >= 89:
            raise ValueError("Zone de recherche polaire non prise en charge.")
        lon_pad = pad / math.cos(math.radians(max(abs(south), abs(north))))
        west, east = min(p[1] for p in points) - lon_pad, max(p[1] for p in points) + lon_pad
        if west < -180 or east > 180:
            raise ValueError("Zone traversant l'antimeridien non prise en charge.")
        return south, west, north, east

    def refine_summit(self, lat0, lon0, alt, radius_m):
        """Point du MNT proche de (lat0, lon0) dont l'altitude colle à alt (alt=None : le plus haut)."""
        step = 30.0
        off = np.arange(-radius_m, radius_m + step, step)
        dy, dx = np.meshgrid(off, off, indexing="ij")
        dist = np.hypot(dx, dy)
        m = dist <= radius_m
        dy, dx, dist = dy[m], dx[m], dist[m]
        lat = lat0 + dy / 111_320.0
        lon = lon0 + dx / (111_320.0 * math.cos(math.radians(lat0)))
        elev = np.asarray(self.terrain.elevations(list(zip(lat.tolist(), lon.tolist()))), dtype=float)
        score = (np.abs(elev - alt) if alt is not None else -elev) + 0.02 * dist
        j = int(np.argmin(score))
        return float(lat[j]), float(lon[j]), float(elev[j]), float(dist[j])

    def compute_angle_matrix(self):
        OBS = self.observer.model_dump()
        az0, az1, step = OBS["az_start"], OBS["az_end"], OBS["az_step"]
        azs = np.arange(az0, az1 + step / 2, step)
        ds = np.arange(OBS["dist_step_m"], OBS["max_dist_m"] + OBS["dist_step_m"] / 2, OBS["dist_step_m"])
        print(f"Grille : {len(azs)} azimuts × {len(ds)} distances = {len(azs) * len(ds):,} points MNT".replace(",", " "))
        pts = [self.destination_point(OBS["lat"], OBS["lon"], float(a), float(d)) for a in azs for d in ds]
        elev = np.array(self.terrain.elevations(pts), dtype=float).reshape(len(azs), len(ds))
        drop = (1.0 - OBS["refraction_k"]) * ds**2 / (2.0 * OBS["earth_radius_m"])
        ang = np.degrees(np.arctan2(elev - drop[None, :] - OBS["alt_m"], ds[None, :]))
        return azs, ds, ang, elev

    def crest_candidates(self, P, azs, ds, ang, elev, az_f, sil):
        pk, _ = find_peaks(sil, prominence=P["cand_prominence_deg"])
        out = []
        for j in pk:
            az = float(az_f[j])
            i = int(np.argmin(np.abs(azs - az)))
            k = int(np.argmax(ang[i]))
            lat, lon = self.destination_point(self.observer.lat, self.observer.lon, float(azs[i]), float(ds[k]))
            out.append(dict(az=az, dist=float(ds[k]), lat=lat, lon=lon, alt=float(elev[i, k])))
        return out
