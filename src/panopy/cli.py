from __future__ import annotations

import argparse
from pathlib import Path
import sys

from pydantic import ValidationError
import requests
from rasterio.errors import RasterioError
import yaml

from .config import Execution, Project, load_project
from .data import fetch_data, validate_data


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Generer un poster panoramique a partir d'un projet YAML.")
    ap.add_argument("--project", type=Path, default=Path("projects") / "cintegabelle" / "project.yaml",
                    help="configuration du projet (chemins internes relatifs a ce fichier)")
    action = ap.add_mutually_exclusive_group()
    action.add_argument("--validate", action="store_true", help="verifier la configuration et les donnees, sans rendu")
    action.add_argument("--fetch", choices=["dem", "peaks", "near", "all"], help="preparer explicitement les donnees manquantes")
    action.add_argument("--discover", action="store_true", help="lister les edifices proches dans le champ")
    ap.add_argument("--overwrite-data", action="store_true", help="autoriser --fetch a remplacer les donnees existantes")
    ap.add_argument("--preset", help="format, liste separee par des virgules ou all")
    ap.add_argument("--theme", help="theme, liste separee par des virgules ou all")
    ap.add_argument("--outdir", type=Path, help="dossier de sortie (relatif au repertoire courant pour cette option CLI)")
    ap.add_argument("--cartouche", choices=["on", "off"])
    ap.add_argument("--silhouette", choices=["on", "off"])
    ap.add_argument("--visibility", choices=["silhouette", "layers"])
    grain = ap.add_mutually_exclusive_group()
    grain.add_argument("--no-grain", action="store_true", default=None)
    grain.add_argument("--grain", dest="no_grain", action="store_false")
    ap.add_argument("--dpi", type=int)
    ap.add_argument("--preview", action=argparse.BooleanOptionalAction, default=None,
                    help="ajouter un PNG leger aux exports finaux, comme dans la version historique")
    ap.add_argument("--preview-dpi", type=int)
    return ap


def apply_overrides(project: Project, args: argparse.Namespace) -> Project:
    values = project.execution.model_dump()
    for key in ("cartouche", "silhouette", "visibility", "no_grain", "dpi", "preview", "preview_dpi"):
        value = getattr(args, key)
        if value is not None:
            values[key] = value
    if args.outdir is not None:
        values["outdir"] = args.outdir.resolve()
    for arg, key, pool in ((args.preset, "presets", project.formats), (args.theme, "themes", project.themes)):
        if arg is not None:
            values[key] = list(pool) if arg == "all" else [name.strip() for name in arg.split(",")]
    execution = Execution.model_validate(values)
    return Project.model_validate({**project.model_dump(), "execution": execution})


def main(argv: list[str] | None = None) -> None:
    ap = parser()
    args = ap.parse_args(argv)
    if args.overwrite_data and not args.fetch:
        ap.error("--overwrite-data necessite --fetch")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        project = apply_overrides(load_project(args.project), args)
        if args.fetch:
            fetch_data(project, args.fetch, args.overwrite_data)
        elif args.validate:
            validate_data(project)
            print("Configuration valide.")
        else:
            from .engine import run
            run(project, args.project, discover_only=args.discover)
    except (OSError, ValueError, ValidationError, yaml.YAMLError, requests.RequestException, RasterioError) as exc:
        ap.exit(1, f"Erreur : {exc}\n")
