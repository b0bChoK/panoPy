from __future__ import annotations

import hashlib
import importlib.metadata
import json
from contextlib import contextmanager
from pathlib import Path
import platform

import matplotlib
matplotlib.use("Agg")
from matplotlib import font_manager
import matplotlib.pyplot as plt
import yaml

from .config import Project
from .data import validate_data
from .geometry import Geometry
from .prepare import discover, prepare
from .render import render
from .terrain import LocalTerrain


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


def collect_provenance(project: Project, project_file: Path) -> dict:
    inputs = [project.data.peaks_file, project.data.near_file,
              *sorted(project.data.dem_dir.glob("*.tif")), *sorted(project.data.fonts_dir.glob("*.ttf"))]
    hashes = {}
    for path in inputs:
        with path.open("rb") as source:
            digest = hashlib.sha256()
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        hashes[str(path)] = digest.hexdigest()
    return {
        "project_file": str(project_file.resolve()),
        "python": platform.python_version(),
        "packages": {p: importlib.metadata.version(p) for p in
                     ("panopy", "numpy", "scipy", "matplotlib", "rasterio", "requests", "PyYAML", "pydantic")},
        "inputs_sha256": hashes,
        "implementation_sha256": {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(Path(__file__).parent.glob("*.py"))
        },
    }


def write_provenance(project: Project, preset: str, theme: str, provenance: dict, outputs: list[Path]) -> None:
    out = project.execution.outdir
    base = out / f"{project.poster.output_base}_{preset}_{theme}"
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


def run(project: Project, project_file: Path, discover_only: bool = False) -> None:
    if discover_only:
        with LocalTerrain(project.data.dem_dir) as terrain:
            discover(project, Geometry(project.observer, terrain))
        return
    validate_data(project)
    with rendering_context(project), LocalTerrain(project.data.dem_dir) as terrain:
        geo = Geometry(project.observer, terrain)
        provenance = collect_provenance(project, project_file)
        for preset in project.execution.presets:
            params = project.parameters(preset)
            prepared = prepare(project, params, geo)
            for theme in project.execution.themes:
                outputs = render(project, prepared, params, preset, theme)
                write_provenance(project, preset, theme, provenance, outputs)
