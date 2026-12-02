from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path
import subprocess
import sys

from pydantic import ValidationError
import requests
from rasterio.errors import RasterioError
import yaml

from .config import Execution, Project, load_project
from .data import fetch_data, validate_data


def common_options(ap: argparse.ArgumentParser, inherited: bool = False) -> None:
    def add(*names, default=None, **kwargs):
        return ap.add_argument(*names, default=argparse.SUPPRESS if inherited else default, **kwargs)

    add("--project", type=Path, default=Path("projects") / "cintegabelle" / "project.yaml",
                    help="configuration du projet (chemins internes relatifs a ce fichier)")
    add("--overwrite-data", action="store_true", default=False, help="autoriser le remplacement des donnees existantes")
    add("--preset", help="format, liste separee par des virgules ou all")
    add("--theme", help="theme, liste separee par des virgules ou all")
    add("--outdir", type=Path, help="dossier de sortie (relatif au repertoire courant pour cette option CLI)")
    add("--cartouche", choices=["on", "off"])
    add("--silhouette", choices=["on", "off"])
    add("--visibility", choices=["silhouette", "layers"])
    grain = ap.add_mutually_exclusive_group()
    grain.add_argument("--no-grain", action="store_true", default=argparse.SUPPRESS if inherited else None)
    grain.add_argument("--grain", dest="no_grain", action="store_false", default=argparse.SUPPRESS)
    add("--dpi", type=int)
    add("--preview", action=argparse.BooleanOptionalAction,
                    help="ajouter un PNG leger aux exports finaux, comme dans la version historique")
    add("--preview-dpi", type=int)
    add("--quality", choices=["faithful", "fast"], help="qualite de l'apercu : fidele ou grille horizontale allegee")
    add("--formats", help="exports souhaites, separes par des virgules : svg,pdf,png")
    add("--cache-dir", type=Path)
    add("--no-cache", dest="use_cache", action="store_false", help="recalculer sans lire ni ecrire le cache")


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Creer, regler et exporter un poster panoramique.")
    common_options(ap)
    action = ap.add_mutually_exclusive_group()
    action.add_argument("--validate", action="store_true", help="ancienne forme de validate")
    action.add_argument("--fetch", choices=["dem", "peaks", "near", "all"], help="ancienne forme de data fetch")
    action.add_argument("--discover", action="store_true", help="ancienne forme de discover")
    commands = ap.add_subparsers(dest="command")
    for name, help_text in (
        ("validate", "Verifier configuration et donnees"),
        ("discover", "Explorer les edifices proches"),
        ("preview", "Produire uniquement les apercus PNG"),
        ("export", "Produire les fichiers finaux"),
    ):
        common_options(commands.add_parser(name, help=help_text), inherited=True)
    init = commands.add_parser("init", help="Dupliquer une configuration autonome, sans ecraser l'original")
    init.add_argument("destination", type=Path)
    init.add_argument("--from-project", type=Path)
    init.add_argument("--empty-landmarks", action="store_true", help="nouvelle vue : reperes vides et nouveaux chemins OSM")
    init.add_argument("--force", action="store_true", help="autoriser le remplacement du fichier destination")
    data = commands.add_parser("data", help="Preparer les donnees (reseau explicite)")
    fetch = data.add_subparsers(dest="data_command", required=True).add_parser("fetch")
    common_options(fetch, inherited=True)
    fetch.add_argument("selection", choices=["dem", "peaks", "near", "all"], nargs="?", default="all")
    ui = commands.add_parser("ui", help="Ouvrir l'atelier dans une interface web locale")
    ui.add_argument("--project", type=Path, default=argparse.SUPPRESS)
    ui.add_argument("--port", type=int, default=8501)
    return ap


def apply_overrides(project: Project, args: argparse.Namespace) -> Project:
    values = project.execution.model_dump()
    for key in ("cartouche", "silhouette", "visibility", "no_grain", "dpi", "preview", "preview_dpi"):
        value = getattr(args, key)
        if value is not None:
            values[key] = value
    if args.outdir is not None:
        values["outdir"] = args.outdir.resolve()
    for argument, key in (("quality", "preview_quality"), ("use_cache", "use_cache"),
                          ("cache_dir", "cache_dir")):
        value = getattr(args, argument)
        if value is not None:
            values[key] = value.resolve() if isinstance(value, Path) else value
    if args.formats is not None:
        values["formats"] = [s.strip() for s in args.formats.split(",")]
    if args.command in ("preview", "export"):
        values["mode"] = args.command
    for arg, key, pool in ((args.preset, "presets", project.formats), (args.theme, "themes", project.themes)):
        if arg is not None:
            values[key] = list(pool) if arg == "all" else [name.strip() for name in arg.split(",")]
    execution = Execution.model_validate(values)
    return Project.model_validate({**project.model_dump(), "execution": execution})


def main(argv: list[str] | None = None) -> None:
    ap = parser()
    args = ap.parse_args(argv)
    if args.command and (args.fetch or args.validate or args.discover):
        ap.error("choisir une sous-commande ou --validate/--fetch/--discover, pas les deux")
    if args.overwrite_data and not (args.fetch or args.command == "data"):
        ap.error("--overwrite-data necessite data fetch ou --fetch")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        if args.command == "ui":
            if not 1 <= args.port <= 65535:
                raise ValueError("port attendu entre 1 et 65535")
            if any(importlib.util.find_spec(package) is None for package in ("streamlit", "pandas")):
                raise ValueError('Interface absente : installer avec python -m pip install -e ".[ui]"')
            code = subprocess.call([
                sys.executable, "-m", "streamlit", "run", str(Path(__file__).with_name("ui.py")),
                "--server.address=127.0.0.1", f"--server.port={args.port}", "--server.headless=true",
                "--browser.gatherUsageStats=false", "--", "--project", str(args.project.resolve()),
            ])
            if code:
                raise SystemExit(code)
            return
        if args.command == "init":
            from .workspace import clone_project, save_project
            project = load_project(args.from_project or args.project)
            clone = clone_project(project, args.destination, args.empty_landmarks)
            path = save_project(clone, args.destination, args.force)
            print(f"Projet cree : {path}. Adapter le point de vue et les zones OSM avant de preparer les donnees.")
            return
        project = apply_overrides(load_project(args.project), args)
        if args.fetch or args.command == "data":
            fetch_data(project, args.fetch or args.selection, args.overwrite_data)
        elif args.validate or args.command == "validate":
            validate_data(project)
            print("Configuration valide.")
        else:
            from .engine import run
            run(project, args.project, discover_only=args.discover or args.command == "discover")
    except (OSError, ValueError, ValidationError, yaml.YAMLError, requests.RequestException, RasterioError) as exc:
        ap.exit(1, f"Erreur : {exc}\n")
