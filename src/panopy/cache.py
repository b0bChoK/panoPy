from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import tempfile
from zipfile import BadZipFile
from zlib import error as ZlibError

import numpy as np

from .config import Project
from .terrain import LocalTerrain


class CacheError(ValueError):
    pass


class FileHashes:
    def __init__(self):
        self._values: dict[Path, tuple[tuple[int, int, int], str]] = {}

    def digest(self, path: Path) -> str:
        path = path.resolve()
        stat = path.stat()
        stamp = (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        previous = self._values.get(path)
        if previous is not None and previous[0] == stamp:
            return previous[1]
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        after = path.stat()
        if stamp != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise CacheError(f"Fichier modifie pendant la lecture : {path}. Relancer le calcul.")
        value = digest.hexdigest()
        self._values[path] = (stamp, value)
        return value

    def files(self, paths) -> dict[str, str]:
        return {str(Path(path).resolve()): self.digest(Path(path)) for path in sorted(set(paths))}


def key_for(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True).encode("utf-8")).hexdigest()


@dataclass
class CacheStats:
    sample_hits: int = 0
    sample_misses: int = 0
    preparation_hits: int = 0
    preparation_misses: int = 0


PREPARATION_KEYS = (
    "serif", "sans", "font_scale", "poster_cm", "upsample", "smooth_deg", "layer_edges_km",
    "valley_pad_deg", "visibility", "hidden_tol_deg", "hidden_policy", "show_secondary",
    "hint_tol_m", "peak_snap_radius_m", "label_name_alt_gap_cm", "max_auto", "fill_gap_deg",
    "near_snap", "accent_layers_km", "cand_prominence_deg",
)


class CalculationCache:
    def __init__(self, directory: Path, project: Project, hashes: FileHashes):
        self.directory = directory
        self.hashes = hashes
        self.stats = CacheStats()
        self.terrain_inputs = hashes.files(project.data.dem_dir.glob("*.tif"))
        package = Path(__file__).parent
        self.terrain_key = key_for({
            "version": 1, "inputs": self.terrain_inputs,
            "implementation": hashes.files([package / "terrain.py", package / "cache.py"]),
            "libraries": {p: importlib.metadata.version(p) for p in ("numpy", "scipy", "rasterio")},
        })

    def path(self, category: str, key: str) -> Path:
        return self.directory / category / f"{key}.npz"

    def store(self, path: Path, **arrays) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".npz", delete=False) as target:
                temporary = Path(target.name)
                np.savez_compressed(target, **arrays)
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def preparation_key(self, project: Project, params: dict) -> str:
        from matplotlib import font_manager
        from .drawing import pick_font
        families = {pick_font(params["serif"]), pick_font(params["sans"])}
        fonts = [Path(f.fname) for f in font_manager.fontManager.ttflist if f.name in families]
        observer = project.observer.model_dump()
        observer.pop("place_name")
        landmarks = project.landmarks.model_dump()
        landmarks.pop("sectors")
        package = Path(__file__).parent
        return key_for({
            "version": 1, "terrain": self.terrain_key, "observer": observer,
            "parameters": {k: params[k] for k in PREPARATION_KEYS},
            "landmarks": landmarks, "typography": project.typography.model_dump(),
            "osm": self.hashes.files([project.data.peaks_file, project.data.near_file]),
            "fonts": self.hashes.files(fonts),
            "matplotlib": importlib.metadata.version("matplotlib"),
            "implementation": self.hashes.files([package / name for name in
                                                ("prepare.py", "geometry.py", "drawing.py", "osm.py")]),
        })

    def load_preparation(self, key: str):
        from .prepare import Entry
        path = self.path("preparation", key)
        if not path.exists():
            self.stats.preparation_misses += 1
            print("Cache preparation : calcul.")
            return None
        try:
            with np.load(path, allow_pickle=False) as saved:
                metadata = json.loads(str(saved["metadata"].item()))
                data = {k: saved[k] for k in ("az_f", "sil", "layers", "reps", "spans")}
            if (data["az_f"].ndim != 1 or data["sil"].shape != data["az_f"].shape
                    or data["layers"].ndim != 2 or data["layers"].shape[1] != len(data["az_f"])
                    or data["reps"].shape != (data["layers"].shape[0],)
                    or data["spans"].shape != (data["layers"].shape[0], 2)
                    or set(metadata) != {"serif", "sans", "y_min", "places", "accent_az", "entries", "landmark_details",
                                         "diagnostics"}
                    or not isinstance(metadata["diagnostics"], str)
                    or not all(np.isfinite(v).all() for v in data.values())):
                raise ValueError("dimensions ou valeurs invalides")
            data.update(metadata)
            data["entries"] = [Entry(**e) for e in metadata["entries"]]
            data["spans"] = [tuple(s) for s in data["spans"]]
        except (OSError, ValueError, KeyError, TypeError, BadZipFile, EOFError, ZlibError) as exc:
            raise CacheError(f"Cache illisible : {path}. Supprimer ce fichier ou utiliser --no-cache : {exc}") from exc
        self.stats.preparation_hits += 1
        print("Cache preparation : reutilise (profils, reperes et mesures).")
        print("Diagnostics de preparation (repris du cache) :")
        print(data["diagnostics"], end="")
        return data

    def store_preparation(self, key: str, data: dict) -> None:
        metadata = {k: data[k] for k in ("serif", "sans", "y_min", "places", "accent_az", "landmark_details", "diagnostics")}
        metadata["entries"] = [asdict(e) for e in data["entries"]]
        self.store(self.path("preparation", key), metadata=np.array(json.dumps(metadata)),
                   **{k: np.asarray(data[k]) for k in ("az_f", "sil", "layers", "reps", "spans")})


class CachedTerrain(LocalTerrain):
    def __init__(self, directory: Path, cache: CalculationCache):
        super().__init__(directory)
        self.cache = cache

    def elevations(self, coords):
        if len(coords) == 0:
            return []
        points = np.asarray(coords, dtype=np.float64)
        key = key_for({"terrain": self.cache.terrain_key, "coords": hashlib.sha256(points.tobytes()).hexdigest(),
                       "shape": points.shape})
        path = self.cache.path("samples", key)
        if path.exists():
            try:
                with np.load(path, allow_pickle=False) as saved:
                    values = saved["values"]
                if values.shape != (len(coords),) or not np.isfinite(values).all():
                    raise ValueError("dimensions ou valeurs invalides")
            except (OSError, ValueError, KeyError, BadZipFile, EOFError, ZlibError) as exc:
                raise CacheError(f"Cache illisible : {path}. Supprimer ce fichier ou utiliser --no-cache : {exc}") from exc
            self.cache.stats.sample_hits += 1
            return values.tolist()
        values = super().elevations(coords)
        self.cache.store(path, values=np.asarray(values))
        self.cache.stats.sample_misses += 1
        return values
