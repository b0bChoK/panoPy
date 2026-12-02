from __future__ import annotations

import os
from pathlib import Path
import tempfile

import yaml

from .config import Landmarks, Project


def project_yaml(project: Project, destination: Path | None = None) -> str:
    raw = project.model_dump(mode="json")
    if destination is not None:
        base = destination.resolve().parent
        def relative(path: str) -> str:
            if os.path.splitdrive(path)[0].casefold() != os.path.splitdrive(base)[0].casefold():
                return path
            return os.path.relpath(path, base)
        for key in ("dem_dir", "fonts_dir", "peaks_file", "near_file"):
            raw["data"][key] = relative(raw["data"][key])
        for key in ("outdir", "cache_dir"):
            if raw["execution"][key] is not None:
                raw["execution"][key] = relative(raw["execution"][key])
    return yaml.safe_dump(raw, sort_keys=False, allow_unicode=True)


def save_project(project: Project, destination: Path, overwrite: bool = False) -> Path:
    destination = destination.resolve()
    text = project_yaml(project, destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not overwrite:
        with destination.open("x", encoding="utf-8") as target:
            target.write(text)
    else:
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent,
                                             suffix=".tmp", delete=False) as target:
                temporary = Path(target.name)
                target.write(text)
            temporary.replace(destination)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    return destination


def clone_project(project: Project, destination: Path, empty_landmarks: bool = False) -> Project:
    raw = project.model_dump()
    raw["execution"].update(outdir=destination.resolve().parent / "out", cache_dir=None)
    if empty_landmarks:
        raw["landmarks"] = Landmarks(sectors=[], peaks=[], fixed=[], near=[], nudge_deg={})
        raw["data"].update(peaks_file=destination.resolve().parent / "data" / "peaks_osm.json",
                           near_file=destination.resolve().parent / "data" / "near_osm.json")
    return Project.model_validate(raw)
