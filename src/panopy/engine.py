from __future__ import annotations

import hashlib
import importlib.metadata
import json
from contextlib import contextmanager, redirect_stdout
from dataclasses import dataclass, field
from pathlib import Path
from io import StringIO
import platform
from threading import RLock
from time import perf_counter

import matplotlib
matplotlib.use("Agg")
from matplotlib import font_manager
import matplotlib.pyplot as plt
import yaml

from .config import Project
from .cache import CalculationCache, CachedTerrain, CacheStats, FileHashes
from .data import check_dem, validate_data
from .geometry import Geometry
from .prepare import discover, prepare, prepare_terrain
from .render import render
from .terrain import LocalTerrain

RENDER_LOCK = RLock()


@dataclass
class RunResult:
    outputs: list[Path]
    cache: CacheStats
    elapsed_s: float
    project: Project
    automatic_peaks: list[str] = field(default_factory=list)
    landmark_details: list[dict] = field(default_factory=list)


def register_fonts(project: Project) -> None:
    for font in project.data.fonts_dir.glob("*.ttf"):
        font_manager.fontManager.addfont(str(font))


@contextmanager
def rendering_context(project: Project):
    manager = font_manager.fontManager
    original_fonts = manager.ttflist[:]
    original_figures = set(plt.get_fignums())
    try:
        register_fonts(project)
        with plt.rc_context():
            yield
    finally:
        manager.ttflist[:] = original_fonts
        # Matplotlib n'expose pas d'API de retrait des polices ajoutees par projet.
        manager._findfont_cached.cache_clear()
        for number in set(plt.get_fignums()) - original_figures:
            plt.close(number)


def collect_provenance(project: Project, project_file: Path, hashes: FileHashes | None = None) -> dict:
    inputs = [project.data.peaks_file, project.data.near_file,
              *sorted(project.data.dem_dir.glob("*.tif")), *sorted(project.data.fonts_dir.glob("*.ttf"))]
    hashes = hashes or FileHashes()
    return {
        "project_file": str(project_file.resolve()),
        "python": platform.python_version(),
        "packages": {p: importlib.metadata.version(p) for p in
                     ("panopy", "numpy", "scipy", "matplotlib", "rasterio", "requests", "truststore", "PyYAML", "pydantic")},
        "inputs_sha256": hashes.files(inputs),
        "implementation_sha256": {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(Path(__file__).parent.glob("*.py"))
        },
    }


def write_provenance(project: Project, preset: str, theme: str, provenance: dict, outputs: list[Path]) -> None:
    out = project.execution.outdir
    suffix = "_preview" if project.execution.mode == "preview" else ""
    base = out / f"{project.poster.output_base}_{preset}_{theme}{suffix}"
    effective = base.with_name(base.name + "_effective.yaml")
    raw = project.model_dump(mode="json")
    raw["execution"].update(presets=[preset], themes=[theme])
    effective.write_text(yaml.safe_dump(raw, sort_keys=False, allow_unicode=True), encoding="utf-8")
    manifest = {
        **provenance,
        "effective_config": str(effective),
        "outputs_sha256": {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in outputs},
    }
    base.with_name(base.name + "_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def preview_project(project: Project) -> Project:
    if project.execution.mode != "preview" or project.execution.preview_quality != "fast":
        return project
    raw = project.model_dump()
    raw["observer"]["az_step"] = max(project.observer.az_step,
                                    min(0.25, (project.observer.az_end - project.observer.az_start) / 2))
    return Project.model_validate(raw)


def run(project: Project, project_file: Path, discover_only: bool = False) -> RunResult:
    with RENDER_LOCK:
        return _run(project, project_file, discover_only)


def framing_relief(project: Project, project_file: Path) -> dict:
    with RENDER_LOCK:
        check_dem(project)
        cache = CalculationCache(project.execution.cache_dir or project_file.resolve().parent / ".panopy" / "cache",
                                 project, FileHashes()) if project.execution.use_cache else None
        terrain = CachedTerrain(project.data.dem_dir, cache) if cache else LocalTerrain(project.data.dem_dir)
        with terrain:
            data, _ = prepare_terrain(project, project.parameters(project.execution.presets[0]),
                                      Geometry(project.observer, terrain))
        return data


def _run(project: Project, project_file: Path, discover_only: bool) -> RunResult:
    start = perf_counter()
    project = preview_project(project)
    stats = CacheStats()
    if discover_only:
        with LocalTerrain(project.data.dem_dir) as terrain:
            discover(project, Geometry(project.observer, terrain))
        return RunResult([], stats, perf_counter() - start, project)
    validate_data(project)
    hashes = FileHashes()
    cache = CalculationCache(project.execution.cache_dir or project_file.resolve().parent / ".panopy" / "cache",
                             project, hashes) if project.execution.use_cache else None
    outputs = []
    automatic_peaks: list[str] = []
    details: dict[str, dict] = {}
    terrain = CachedTerrain(project.data.dem_dir, cache) if cache else LocalTerrain(project.data.dem_dir)
    with rendering_context(project), terrain:
        geo = Geometry(project.observer, terrain)
        plt.rcParams["svg.fonttype"] = "path"
        plt.rcParams["pdf.fonttype"] = 42
        provenance = collect_provenance(project, project_file, hashes)
        for preset in project.execution.presets:
            params = project.parameters(preset)
            key = cache.preparation_key(project, params) if cache else None
            prepared = cache.load_preparation(key) if cache else None
            if prepared is None:
                diagnostics = StringIO()
                try:
                    with redirect_stdout(diagnostics):
                        prepared = prepare(project, params, geo)
                finally:
                    print(diagnostics.getvalue(), end="")
                prepared["diagnostics"] = diagnostics.getvalue()
                if cache:
                    cache.store_preparation(key, prepared)
            for entry in prepared["entries"]:
                if entry.kind == "auto" and entry.name not in automatic_peaks:
                    automatic_peaks.append(entry.name)
            for item in prepared["landmark_details"]:
                details[item["key"]] = item
            for theme in project.execution.themes:
                files = render(project, prepared, params, preset, theme)
                outputs.extend(files)
                write_provenance(project, preset, theme, provenance, files)
    if cache:
        stats = cache.stats
        print(f"Cache MNT : {stats.sample_hits} reutilisations, {stats.sample_misses} calculs.")
    elapsed = perf_counter() - start
    print(f"Termine en {elapsed:.2f} s.")
    return RunResult(outputs, stats, elapsed, project, automatic_peaks, list(details.values()))
