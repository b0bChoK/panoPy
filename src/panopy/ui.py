from __future__ import annotations

import argparse
from contextlib import redirect_stdout
from dataclasses import dataclass
from io import BytesIO, StringIO
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image
import requests
from rasterio.errors import RasterioError
import streamlit as st
import yaml

from panopy.cache import key_for
from panopy.config import Project, UniqueLoader, load_project, resolve_paths
from panopy.data import fetch_data, validate_data
from panopy.engine import RENDER_LOCK, run
from panopy.geometry import Geometry
from panopy.osm import load_peaks
from panopy.prepare import discover_rows
from panopy.terrain import LocalTerrain
from panopy.workspace import clone_project, project_yaml, save_project

ERRORS = (OSError, ValueError, yaml.YAMLError, requests.RequestException, RasterioError)
LABELS = {
    "observer": "Point de vue", "lat": "Latitude", "lon": "Longitude", "alt_m": "Altitude de l'oeil (m)",
    "az_start": "Azimut de gauche (degres)", "az_end": "Azimut de droite (degres)",
    "az_step": "Pas horizontal (degres)", "max_dist_m": "Portee (m)", "dist_step_m": "Pas radial (m)",
    "place_name": "Lieu", "title": "Titre", "exaggeration": "Exageration verticale",
    "layer_edges_km": "Bornes des strates (km)", "valley_pad_deg": "Marge sous le relief (degres)",
    "show_secondary": "Afficher les sommets secondaires", "output_base": "Prefixe des fichiers",
    "outdir": "Dossier de sortie", "dpi": "Resolution (DPI)", "preview_dpi": "Resolution de l'apercu (DPI)",
    "dem_dir": "Dossier des tuiles", "fonts_dir": "Dossier des polices", "user_agent": "Identification et contact OSM",
    "peaks_bbox": "Zone des sommets [sud, ouest, nord, est]", "near_bbox": "Zone proche [sud, ouest, nord, est]",
}


@dataclass
class YamlInput:
    text: str


def decode(value):
    if isinstance(value, YamlInput):
        return yaml.load(value.text, Loader=UniqueLoader)
    if isinstance(value, dict):
        return {k: decode(v) for k, v in value.items()}
    return value


def edit_object(value: dict, schema: dict, path: str, definitions: dict) -> dict:
    if "$ref" in schema:
        schema = definitions[schema["$ref"].split("/")[-1]]
    properties = schema.get("properties", {})
    return {key: edit_value(item, properties.get(key, schema.get("additionalProperties", {})),
                            f"{path}.{key}", definitions, key) for key, item in value.items()}


def edit_value(value, schema: dict, path: str, definitions: dict, name: str):
    if "$ref" in schema:
        schema = definitions[schema["$ref"].split("/")[-1]]
    key = f"editor_{st.session_state.revision}{path}"
    label = LABELS.get(name, schema.get("title", name))
    if "anyOf" in schema:
        options = [s for s in schema["anyOf"] if s.get("type") != "null"]
        if st.checkbox(f"{label} : automatique", value=value is None, key=key + "_auto"):
            return None
        schema = options[0]
        if value is None:
            value = {"number": 1.0, "integer": 1, "string": ""}.get(schema.get("type"), "")
    if isinstance(value, dict):
        if not value or all(not isinstance(v, dict) for v in value.values()) and not schema.get("properties"):
            return YamlInput(st.text_area(label + " (YAML)", yaml.safe_dump(value, allow_unicode=True),
                                          key=key, height=90))
        with st.expander(label):
            return edit_object(value, schema, path, definitions)
    if isinstance(value, list):
        return YamlInput(st.text_area(label + " (liste YAML)",
                                     yaml.safe_dump(value, allow_unicode=True, default_flow_style=True).strip(),
                                     key=key, height=80))
    if "enum" in schema:
        options = schema["enum"]
        return st.selectbox(label, options, index=options.index(value) if value in options else 0, key=key)
    if isinstance(value, bool):
        return st.checkbox(label, value=value, key=key)
    if isinstance(value, (int, float)):
        integer = isinstance(value, int)
        coordinates = name in ("lat", "lon")
        return st.number_input(label, value=value, step=1 if integer else 0.00001 if coordinates else 0.01,
                               format="%d" if integer else "%.6f" if coordinates else "%g",
                               key=key, help=f"Parametre : {name}")
    if schema.get("pattern") == "^#[0-9a-fA-F]{6}$":
        return st.color_picker(label, value=value, key=key)
    return st.text_input(label, value=str(value), key=key, help=f"Parametre : {name}")


def edit_landmarks(raw: dict) -> dict:
    result = {}
    for section, columns in (
        ("peaks", ["name", "tier", "altitude_hint_m"]),
        ("fixed", ["name", "lat", "lon", "alt_m", "tier"]),
        ("near", ["name", "osm_id", "lat", "lon", "h_m", "ridge"]),
        ("sectors", ["name", "az_min", "az_max", "position"]),
    ):
        st.subheader({"peaks": "Sommets", "fixed": "Villes et sites", "near": "Edifices proches", "sectors": "Massifs"}[section])
        options = (["primary", "secondary"] if section == "peaks" else ["ski", "site", "place"])
        config = {
            "name": st.column_config.TextColumn("Nom", required=True),
            "tier": st.column_config.SelectboxColumn("Niveau", options=options, required=True, default=options[0]),
            "position": st.column_config.SelectboxColumn("Position", options=["top", "bottom"], default="top"),
            "h_m": st.column_config.NumberColumn("Hauteur ajoutee (m)", default=0.0),
            "ridge": st.column_config.CheckboxColumn("Ancrer sur la crete", default=False),
        }
        frame = pd.DataFrame(raw[section], columns=columns)
        for column in ("lat", "lon", "alt_m", "altitude_hint_m", "h_m", "az_min", "az_max"):
            if column in frame:
                frame[column] = frame[column].astype("float64")
                config[column] = st.column_config.NumberColumn(
                    LABELS.get(column, column), required=column in ("alt_m", "az_min", "az_max"),
                    format="%.6f" if column in ("lat", "lon") else "%g")
        edited = st.data_editor(frame, num_rows="dynamic", column_config=config, hide_index=True,
                                width="stretch", key=f"landmarks_{st.session_state.revision}_{section}")
        result[section] = edited.astype(object).where(edited.notna(), None).to_dict("records")
    result["nudge_deg"] = YamlInput(st.text_area(
        "Corrections horizontales en degres : {nom: decalage}",
        yaml.safe_dump(raw["nudge_deg"], allow_unicode=True), key=f"nudges_{st.session_state.revision}"))
    return result


def replace_project(project: Project, message: str) -> None:
    st.session_state.project = project
    st.session_state.revision += 1
    st.session_state.notice = message
    st.session_state.pop("exports", None)
    st.session_state.near_candidates = []
    st.rerun()


def configuration(project: Project) -> None:
    schema = Project.model_json_schema()
    definitions = schema["$defs"]
    raw = project.model_dump(mode="json")
    st.caption("Modifier les champs puis appliquer. Aucun rendu ni enregistrement automatique.")
    with st.form(f"configuration_{st.session_state.revision}"):
        view, landmarks, style, output = st.tabs(["Point de vue et donnees", "Reperes", "Style et formats", "Execution"])
        with view:
            raw["observer"] = edit_object(raw["observer"], schema["properties"]["observer"], ".observer", definitions)
            with st.expander("Sources de donnees et chemins"):
                raw["data"] = edit_object(raw["data"], schema["properties"]["data"], ".data", definitions)
        with landmarks:
            raw["landmarks"] = edit_landmarks(raw["landmarks"])
        with style:
            for section in ("poster", "themes", "formats", "typography"):
                with st.expander({"poster": "Relief et textes", "themes": "Themes et palettes", "formats": "Mise en page",
                                  "typography": "Typographie"}[section]):
                    raw[section] = edit_object(raw[section], schema["properties"][section], f".{section}", definitions)
        with output:
            raw["execution"] = edit_object(raw["execution"], schema["properties"]["execution"], ".execution", definitions)
        apply = st.form_submit_button("Appliquer les reglages", type="primary")
    if apply:
        try:
            validated = resolve_paths(Project.model_validate(decode(raw)), st.session_state.project_file.parent)
            replace_project(validated, "Reglages appliques. Generer un nouvel apercu pour les visualiser.")
        except ERRORS as exc:
            st.error(str(exc))
    with st.expander("Avance : modifier ou ajouter n'importe quel parametre, theme ou format"):
        with st.form(f"advanced_{st.session_state.revision}"):
            text = st.text_area("Configuration autonome YAML", project_yaml(project), height=350)
            advanced = st.form_submit_button("Appliquer le YAML")
        if advanced:
            try:
                validated = resolve_paths(Project.model_validate(yaml.load(text, Loader=UniqueLoader)),
                                          st.session_state.project_file.parent)
                replace_project(validated, "Configuration YAML appliquee.")
            except ERRORS as exc:
                st.error(str(exc))


def signature(project: Project, preset: str, theme: str) -> str:
    raw = project.model_dump(mode="json")
    raw["execution"].update(presets=[preset], themes=[theme], mode="preview", preview_quality="faithful")
    paths = [project.data.peaks_file, project.data.near_file,
             *project.data.dem_dir.glob("*.tif"), *project.data.fonts_dir.glob("*.ttf")]
    stamps = []
    for path in sorted(paths):
        if path.exists():
            stat = path.stat()
            stamps.append((str(path), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
    return key_for({"project": raw, "files": stamps})


def capture_action(action):
    log = StringIO()
    with RENDER_LOCK, redirect_stdout(log):
        result = action()
    return result, log.getvalue()


def previews(project: Project) -> None:
    st.subheader("Visualiser avant d'exporter")
    a, b, c = st.columns(3)
    preset = a.selectbox("Format a visualiser", list(project.formats))
    theme = b.selectbox("Theme a visualiser", list(project.themes))
    quality = c.selectbox("Qualite de l'apercu", ["faithful", "fast"],
                           format_func=lambda q: "Fidele au relief final" if q == "faithful" else "Rapide (relief approximatif)")
    current_signature = signature(project, preset, theme)
    if st.button("Generer l'apercu", type="primary", key="generate_preview"):
        raw = project.model_dump()
        raw["execution"].update(presets=[preset], themes=[theme], mode="preview", preview_quality=quality)
        try:
            with st.spinner("Preparation et rendu local..."):
                result, log = capture_action(lambda: run(Project.model_validate(raw), st.session_state.project_file))
            image = next(p for p in result.outputs if p.name.endswith("_preview.png"))
            history = st.session_state.history
            number = st.session_state.get("variant_number", 0) + 1
            st.session_state.variant_number = number
            history.append({"label": f"Variante {number} - {preset} {theme} ({quality})",
                            "png": image.read_bytes(), "project": project.model_dump(mode="json"),
                            "signature": current_signature, "quality": quality, "preset": preset, "theme": theme})
            st.session_state.history = history[-6:]
            st.session_state.last_log = log
            st.session_state.last_time = result.elapsed_s
        except ERRORS as exc:
            st.error(str(exc))
    history = st.session_state.history
    latest = history[-1] if history else None
    if latest is not None:
        if latest["signature"] != current_signature:
            st.warning("L'apercu affiche ne correspond plus aux reglages ou donnees actuels. Le regenerer avant l'export.")
        if latest["quality"] == "fast":
            st.warning("Apercu rapide : la grille horizontale est simplifiee. L'export final conserve la precision du projet.")
        st.caption(f"Dernier calcul : {st.session_state.last_time:.2f} s. {latest['label']}")
        st.image(latest["png"], width="stretch")
        zoom = st.slider("Zoom de detail", 1.0, 4.0, 1.0, 0.25)
        if zoom > 1:
            x = st.slider("Centre horizontal (%)", 0, 100, 50)
            y = st.slider("Centre vertical (%)", 0, 100, 50)
            with Image.open(BytesIO(latest["png"])) as image:
                w, h = image.size
                cw, ch = w / zoom, h / zoom
                left, top = (w - cw) * x / 100, (h - ch) * y / 100
                st.image(image.crop((left, top, left + cw, top + ch)), width="stretch")
        st.download_button("Telecharger l'apercu", latest["png"], file_name=f"{project.poster.output_base}_preview.png",
                           mime="image/png")
    if len(history) >= 2:
        with st.expander("Comparer deux variantes"):
            for i, column in enumerate(st.columns(2)):
                with column:
                    selected = st.selectbox(f"Variante {'A' if i == 0 else 'B'}", range(len(history)),
                                             index=max(0, len(history) - 2 + i),
                                             format_func=lambda n: history[n]["label"])
                    st.image(history[selected]["png"], width="stretch")
                    if st.button("Reprendre ces reglages", key=f"restore_{i}"):
                        replace_project(Project.model_validate(history[selected]["project"]), "Variante restauree.")
    with st.expander("Diagnostics du dernier rendu"):
        st.code(st.session_state.get("last_log", "Aucun rendu pour le moment."), language="text")
    st.caption("L'export utilise les reglages appliques, jamais une ancienne image d'apercu.")
    export_formats = st.multiselect("Fichiers finaux", ["svg", "pdf", "png"], default=project.execution.formats)
    can_export = latest is not None and latest["signature"] == current_signature and bool(export_formats)
    if st.button("Exporter la version finale", disabled=not can_export, key="export_final"):
        raw = project.model_dump()
        raw["execution"].update(presets=[preset], themes=[theme], mode="export", preview=False, formats=export_formats)
        try:
            with st.spinner("Export final en cours..."):
                result, log = capture_action(lambda: run(Project.model_validate(raw), st.session_state.project_file))
            st.session_state.last_log = log
            st.success(f"Export termine dans {project.execution.outdir}")
            st.session_state.exports = {p.name: p.read_bytes() for p in result.outputs}
            st.session_state.export_signature = current_signature
        except ERRORS as exc:
            st.error(str(exc))
    downloads = st.session_state.get("exports", {}) if st.session_state.get("export_signature") == current_signature else {}
    for name, content in downloads.items():
        st.download_button(f"Telecharger {name}", content, file_name=name, key=f"download_{name}")


def sources(project: Project) -> None:
    if st.button("Verifier configuration et donnees", key="validate_data"):
        try:
            _, log = capture_action(lambda: validate_data(project))
            st.success(log)
        except ERRORS as exc:
            st.error(str(exc))
    st.caption("Rendu hors ligne. Les boutons ci-dessous sont les seules actions de telechargement.")
    selection = st.selectbox("Donnees a recuperer", ["dem", "peaks", "near", "all"])
    overwrite = st.checkbox("Remplacer les donnees deja presentes (peut modifier le panorama)")
    if st.button("Telecharger les donnees selectionnees"):
        try:
            with st.spinner("Telechargement explicite..."):
                _, log = capture_action(lambda: fetch_data(project, selection, overwrite))
            st.success(log or "Preparation terminee.")
        except ERRORS as exc:
            st.error(str(exc))
    if st.button("Explorer les edifices proches"):
        try:
            with st.spinner("Lecture du terrain proche..."), RENDER_LOCK, LocalTerrain(project.data.dem_dir) as terrain:
                rows = discover_rows(project, Geometry(project.observer, terrain))
            st.session_state.near_candidates = rows
        except ERRORS as exc:
            st.error(str(exc))
    candidates = st.session_state.get("near_candidates", [])
    if candidates:
        st.dataframe(candidates, hide_index=True, width="stretch")
        selected = st.selectbox("Edifice a ajouter", range(len(candidates)),
                                format_func=lambda i: f"{candidates[i]['name']} - {candidates[i]['osm_id']}")
        if st.button("Ajouter cet edifice aux reperes"):
            raw = project.model_dump()
            row = candidates[selected]
            if any(p.osm_id == row["osm_id"] for p in project.landmarks.near):
                st.info("Cet edifice est deja selectionne.")
            else:
                raw["landmarks"]["near"].append(dict(name=row["name"], osm_id=row["osm_id"], h_m=0.0, ridge=False))
                replace_project(Project.model_validate(raw), "Edifice ajoute. Ajuster sa hauteur et son ancrage dans Reperes.")
    with st.expander("Rechercher un sommet dans les donnees OSM locales"):
        query = st.text_input("Nom du sommet a rechercher")
        if query:
            try:
                geo = Geometry(project.observer, LocalTerrain(project.data.dem_dir))
                matches = []
                for peak in load_peaks(project.data.peaks_file):
                    if query.casefold() not in peak["name"].casefold():
                        continue
                    az, distance = geo.bearing_and_distance(peak["lat"], peak["lon"])
                    if project.observer.az_start <= az <= project.observer.az_end and distance <= project.observer.max_dist_m:
                        matches.append(peak)
                if matches:
                    index = st.selectbox("Sommet OSM", range(len(matches)),
                                          format_func=lambda i: f"{matches[i]['name']} ({matches[i]['key']})")
                    tier = st.selectbox("Niveau du nouveau sommet", ["primary", "secondary"])
                    if st.button("Ajouter ce sommet"):
                        peak = matches[index]
                        if any(p.name == peak["name"] for p in project.landmarks.peaks):
                            st.info("Ce sommet est deja selectionne.")
                        else:
                            raw = project.model_dump()
                            raw["landmarks"]["peaks"].append(dict(name=peak["name"], tier=tier,
                                altitude_hint_m=peak["ele"] if np.isfinite(peak["ele"]) else None))
                            replace_project(Project.model_validate(raw), "Sommet ajoute.")
                else:
                    st.info("Aucun sommet correspondant dans le champ et la portee.")
            except ERRORS as exc:
                st.error(str(exc))


def sidebar(project: Project) -> None:
    with st.sidebar:
        st.header("Projet local")
        st.caption(str(st.session_state.project_file))
        with st.form("open_project"):
            path = st.text_input("Chemin du projet YAML", str(st.session_state.project_file))
            open_clicked = st.form_submit_button("Ouvrir")
        if open_clicked:
            try:
                loaded = load_project(Path(path))
                st.session_state.project_file = Path(path).resolve()
                st.session_state.near_candidates = []
                replace_project(loaded, "Projet ouvert.")
            except ERRORS as exc:
                st.error(str(exc))
        with st.form("save_project"):
            target = st.text_input("Enregistrer sous", str(st.session_state.project_file.with_name("edition.yaml")))
            overwrite = st.checkbox("Autoriser le remplacement de ce YAML")
            save_clicked = st.form_submit_button("Enregistrer les reglages")
        if save_clicked:
            try:
                saved = save_project(project, Path(target), overwrite)
                st.success(f"Enregistre : {saved}")
            except ERRORS as exc:
                st.error(str(exc))
        with st.expander("Dupliquer / creer un autre point de vue"):
            with st.form("clone_project"):
                destination = st.text_input("Nouveau fichier projet", str(st.session_state.project_file.parent.parent
                                                                        / "nouvelle-vue" / "project.yaml"))
                empty = st.checkbox("Nouvelle vue : reperes vides et fichiers OSM distincts")
                create = st.form_submit_button("Creer et ouvrir la copie")
            if create:
                try:
                    target = Path(destination).resolve()
                    cloned = clone_project(project, target, empty)
                    save_project(cloned, target)
                    st.session_state.project_file = target
                    st.session_state.near_candidates = []
                    replace_project(cloned, "Copie creee. Adapter position, zones OSM et titre.")
                except ERRORS as exc:
                    st.error(str(exc))
        st.download_button("Telecharger la configuration", project_yaml(project), file_name="panorama.yaml",
                           mime="application/yaml")


def main() -> None:
    st.set_page_config(page_title="panoPy - Atelier panorama", layout="wide")
    st.title("panoPy - Atelier panorama")
    st.caption("Configurer, comparer et exporter. Calcul et fichiers restent sur cette machine.")
    if "project" not in st.session_state:
        parser = argparse.ArgumentParser()
        parser.add_argument("--project", type=Path, default=Path("projects") / "cintegabelle" / "project.yaml")
        args, _ = parser.parse_known_args()
        try:
            st.session_state.project = load_project(args.project)
            st.session_state.project_file = args.project.resolve()
        except ERRORS as exc:
            st.error(str(exc))
            path = st.text_input("Chemin d'un projet existant")
            if st.button("Ouvrir ce projet") and path:
                try:
                    st.session_state.project = load_project(Path(path))
                    st.session_state.project_file = Path(path).resolve()
                    st.rerun()
                except ERRORS as error:
                    st.error(str(error))
            st.stop()
    for key, default in (("revision", 0), ("history", [])):
        if key not in st.session_state:
            st.session_state[key] = default
    notice = st.empty()
    if "notice" in st.session_state:
        notice.success(st.session_state.pop("notice"))
    project = st.session_state.project
    sidebar(project)
    settings, preview, data = st.tabs(["Reglages", "Apercu et export", "Donnees et exploration"])
    with settings:
        configuration(project)
    with preview:
        previews(project)
    with data:
        sources(project)


if __name__ == "__main__":
    main()
