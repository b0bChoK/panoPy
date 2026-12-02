# dem_local.py — élévations depuis des tuiles GeoTIFF locales (Copernicus GLO-30)
from pathlib import Path
import numpy as np
import rasterio
from rasterio.merge import merge
from scipy.ndimage import map_coordinates

_MOSAIC = None

def _load(tiles_dir="dem_tiles"):
    global _MOSAIC
    if _MOSAIC is None:
        files = sorted(Path(tiles_dir).glob("*.tif"))
        if not files:
            raise FileNotFoundError(f"Aucune tuile .tif dans {tiles_dir}/")
        srcs = [rasterio.open(f) for f in files]
        arr, tr = merge(srcs, nodata=0)          # tuiles manquantes -> 0
        for s in srcs:
            s.close()
        print(f"    MNT local : {len(files)} tuiles, mosaïque {arr.shape[2]}x{arr.shape[1]} px", flush=True)
        _MOSAIC = (arr[0].astype(np.float32), tr)
    return _MOSAIC

def fetch_elevations_local(coords):
    dem, tr = _load()
    lats = np.array([c[0] for c in coords])
    lons = np.array([c[1] for c in coords])
    rows = (lats - tr.f) / tr.e - 0.5            # centres de pixels
    cols = (lons - tr.c) / tr.a - 0.5
    return map_coordinates(dem, [rows, cols], order=1, mode="nearest").tolist()
