from __future__ import annotations

from contextlib import ExitStack
from pathlib import Path

import numpy as np
import rasterio
from rasterio.merge import merge
from scipy.ndimage import map_coordinates


class TerrainError(ValueError):
    pass


class LocalTerrain:
    """Une mosaique par instance, jamais partagee implicitement entre projets."""

    def __init__(self, directory: Path):
        self.directory = Path(directory)
        self._dem = None
        self._transform = None
        self._valid = None

    def _load(self):
        if self._dem is not None:
            return
        files = sorted(self.directory.glob("*.tif"))
        if not files:
            raise FileNotFoundError(f"Aucune tuile .tif dans {self.directory}")
        nodata = -99999999.0
        with ExitStack() as stack:
            sources = [stack.enter_context(rasterio.open(f)) for f in files]
            for source in sources:
                if source.crs != rasterio.crs.CRS.from_epsg(4326):
                    raise TerrainError(f"{source.name} : MNT attendu en EPSG:4326")
            arr, transform = merge(sources, nodata=nodata, dtype="float32")
        self._dem = arr[0]
        self._transform = transform
        valid = np.isfinite(self._dem) & (self._dem != nodata)
        self._valid = None if valid.all() else valid
        print(f"    MNT local : {len(files)} tuiles, mosaique {arr.shape[2]}x{arr.shape[1]} px", flush=True)

    def elevations(self, coords):
        if len(coords) == 0:
            return []
        self._load()
        dem, tr = self._dem, self._transform
        lats = np.array([c[0] for c in coords])
        lons = np.array([c[1] for c in coords])
        rows = (lats - tr.f) / tr.e - 0.5
        cols = (lons - tr.c) / tr.a - 0.5
        inside = (np.isfinite(rows) & np.isfinite(cols)
                  & (rows >= -0.5) & (rows <= dem.shape[0] - 0.5)
                  & (cols >= -0.5) & (cols <= dem.shape[1] - 0.5))
        if not inside.all():
            idx = int(np.flatnonzero(~inside)[0])
            raise TerrainError(f"MNT hors couverture au point {coords[idx]} : ajouter les tuiles necessaires")
        if self._valid is not None:
            rr, cc = np.clip(rows, 0, dem.shape[0] - 1), np.clip(cols, 0, dem.shape[1] - 1)
            r0, c0 = np.floor(rr).astype(np.intp), np.floor(cc).astype(np.intp)
            r1, c1 = np.minimum(r0 + 1, dem.shape[0] - 1), np.minimum(c0 + 1, dem.shape[1] - 1)
            fy, fx = rr - r0, cc - c0
            invalid = np.zeros(len(rows), dtype=bool)
            for r, wy in ((r0, 1 - fy), (r1, fy)):
                for c, wx in ((c0, 1 - fx), (c1, fx)):
                    invalid |= (wy * wx > 0) & ~self._valid[r, c]
            if invalid.any():
                idx = int(np.flatnonzero(invalid)[0])
                raise TerrainError(f"MNT sans donnee au point {coords[idx]} : verifier les tuiles et leur nodata")
        elevations = map_coordinates(dem, [rows, cols], order=1, mode="nearest")
        if not np.isfinite(elevations).all():
            idx = int(np.flatnonzero(~np.isfinite(elevations))[0])
            raise TerrainError(f"MNT non fini au point {coords[idx]}")
        return elevations.tolist()

    def close(self):
        self._dem = self._transform = self._valid = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
