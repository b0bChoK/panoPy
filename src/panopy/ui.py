from __future__ import annotations

import argparse
from contextlib import redirect_stdout
from dataclasses import dataclass
from io import BytesIO, StringIO
from pathlib import Path

import pandas as pd
from PIL import Image
import requests
from rasterio.errors import RasterioError
import streamlit as st
import yaml

from panopy.cache import key_for
from panopy.config import Project, UniqueLoader, load_project, resolve_paths
from panopy.data import fetch_data, required_tiles, validate_data
from panopy.engine import RENDER_LOCK, run
from panopy.guide import estimate_visibility, local_candidates, reframe, search_online, select_candidate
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
    "refraction_k": "Correction de réfraction atmosphérique", "earth_radius_m": "Rayon terrestre (m)",
    "peaks_file": "Fichier des sommets OSM", "near_file": "Fichier des lieux OSM",
    "overpass_url": "Adresse du service OSM",
    "accent_layers_km": "Strates dont la crête est accentuée (km)", "accent_fade_deg": "Fondu des accents (°)",
    "near_snap": "Ancrer les lieux proches sur la crête", "smooth_deg": "Lissage horizontal du relief (°)",
    "upsample": "Précision du tracé lissé", "haze_length_km": "Distance d'estompage des plans (km)",
    "mist_depth_cm": "Profondeur de la brume (cm)", "mist_strength": "Intensité de la brume",
    "relief_depth_cm": "Profondeur de la lumière du relief (cm)", "relief_smooth": "Lissage de la lumière",
    "echo_n": "Nombre de lignes d'écho", "echo_gap_cm": "Espacement des échos (cm)",
    "label_gap_cm": "Écart entre les étiquettes et le relief (cm)",
    "label_name_alt_gap_cm": "Écart entre nom et altitude (cm)", "label_pad_cm": "Espace entre étiquettes (cm)",
    "hidden_tol_deg": "Tolérance de visibilité (°)", "hidden_policy": "Traitement des sommets masqués",
    "visibility": "Méthode d'estimation de visibilité", "peak_snap_radius_m": "Rayon de recalage des sommets (m)",
    "hint_tol_m": "Tolérance de l'altitude indicative (m)", "cand_prominence_deg": "Relief minimal des crêtes (°)",
    "fill_gap_deg": "Écart minimal entre sommets automatiques (°)", "max_auto": "Nombre maximal de sommets automatiques",
    "compass_step_deg": "Espacement des grandes graduations (°)", "compass_minor_deg": "Espacement des petites graduations (°)",
    "compass_show_degrees": "Afficher les azimuts", "cartouche": "Afficher le cartouche",
    "footer_silhouette": "Afficher la silhouette du pied de page", "title_rule": "Afficher le filet sous le titre",
    "serif": "Polices avec empattements, par ordre de préférence", "sans": "Polices sans empattements, par ordre de préférence",
    "data_credit": "Texte des crédits", "poster_cm": "Largeur et hauteur du poster (cm)",
    "margins_cm": "Marges du poster (cm)", "left": "Marge gauche", "right": "Marge droite",
    "bottom": "Marge basse", "top": "Marge haute", "strip_cm": "Hauteur du bandeau inférieur (cm)",
    "sector_headroom_cm": "Espace réservé aux massifs (cm)", "exaggeration_max": "Limite d'accentuation automatique",
    "font_scale": "Taille générale des textes", "fan_cm": "Espace réservé aux étiquettes (cm)",
    "title_size": "Taille du titre", "title_y_cm": "Hauteur du titre (cm)", "sub_y_cm": "Hauteur du sous-titre (cm)",
    "legend_y_cm": "Hauteur de la légende (cm)", "legend_width_cm": "Largeur de la légende (cm)",
    "cartouche_cm": "Position et hauteur du cartouche (cm)", "footer_sil_cm": "Position et taille de la silhouette (cm)",
    "colors": "Palette de couleurs", "paper": "Papier", "frame": "Cadre", "sky_top": "Haut du ciel",
    "sky_mid": "Milieu du ciel", "sky_horizon": "Ciel à l'horizon", "glow": "Lueur",
    "haze": "Brume lointaine", "near": "Relief proche", "rim": "Contour des crêtes", "light": "Versants éclairés",
    "shade": "Versants ombragés", "ground": "Sol", "ground_bottom": "Bas du sol", "ink": "Texte principal",
    "ink2": "Texte secondaire", "ski": "Stations de ski", "site": "Sites", "sector": "Noms des massifs",
    "cream": "Détails clairs", "accent": "Crêtes accentuées", "relief_light": "Intensité de la lumière du relief",
    "light_dir": "Direction de la lumière", "glow_az": "Direction de la lueur (°)",
    "glow_width_deg": "Largeur de la lueur (°)", "glow_strength": "Intensité de la lueur",
    "glow_height_cm": "Hauteur de la lueur (cm)", "glow_smooth": "Lissage de la lueur",
    "accent_alpha": "Opacité des crêtes accentuées", "accent_lw": "Épaisseur des accents",
    "accent_halo": "Halo des accents", "stars": "Nombre d'étoiles", "grain": "Ajouter du grain au PNG final",
    "grain_strength": "Intensité du grain", "grain_rgb": "Variation de couleur du grain",
    "stars_seed": "Graine des étoiles", "grain_seed": "Graine du grain",
    "labels": "Styles des étiquettes", "markers": "Symboles des repères", "fam": "Famille de police",
    "size": "Taille du nom", "weight": "Graisse du texte", "style": "Style du texte", "color": "Couleur du texte",
    "alt_size": "Taille de l'altitude", "stem_lw": "Épaisseur du trait de repère",
    "presets": "Formats de poster à produire", "themes": "Ambiances à produire",
    "formats": "Types de fichiers finaux", "mode": "Mode de production", "preview": "Ajouter un aperçu à l'export",
    "preview_quality": "Précision de l'aperçu", "no_grain": "Désactiver le grain",
    "use_cache": "Réutiliser les calculs", "cache_dir": "Dossier du cache",
}

HELP = {
    "exaggeration": "Augmente visuellement la hauteur du relief sans modifier les données de terrain.",
    "hidden_policy": "Détermine si les sommets estimés masqués restent visibles comme repères.",
    "max_auto": "Autorise l'ajout automatique de sommets en plus de votre sélection. Zéro désactive ces ajouts.",
    "smooth_deg": "Une valeur plus grande adoucit les crêtes et peut atténuer les détails.",
    "refraction_k": "Modifie l'effet de la courbure terrestre sur les reliefs lointains.",
    "dist_step_m": "Un pas plus petit améliore l'échantillonnage mais ralentit le calcul.",
    "az_step": "Un pas plus petit préserve plus de détails horizontaux mais ralentit le calcul.",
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
                               key=key, help=HELP.get(name, f"Paramètre technique : {name}"))
    if schema.get("pattern") == "^#[0-9a-fA-F]{6}$":
        return st.color_picker(label, value=value, key=key)
    return st.text_input(label, value=str(value), key=key, help=HELP.get(name, f"Paramètre technique : {name}"))


def edit_landmarks(raw: dict) -> dict:
    result = {}
    for section, columns in (
        ("peaks", ["name", "tier", "altitude_hint_m", "osm_id", "lat", "lon", "osm_alt_m", "force_display"]),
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
            "force_display": st.column_config.CheckboxColumn("Conserver même si masqué", default=False),
        }
        frame = pd.DataFrame(raw[section], columns=columns)
        for column in ("lat", "lon", "alt_m", "altitude_hint_m", "osm_alt_m", "h_m", "az_min", "az_max"):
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
    result["excluded_peaks"] = raw["excluded_peaks"]
    return result


def replace_project(project: Project, message: str) -> None:
    st.session_state.project = project
    st.session_state.revision += 1
    st.session_state.notice = message
    st.session_state.pop("exports", None)
    st.session_state.near_candidates = []
    st.session_state.pop("guided_candidates", None)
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


def theme_select(label: str, project: Project, widget_key: str, container=st) -> str:
    options = list(project.themes)
    if st.session_state.get("selected_theme") not in options:
        st.session_state.selected_theme = project.execution.themes[0]
    st.session_state[widget_key] = st.session_state.selected_theme

    def remember():
        st.session_state.selected_theme = st.session_state[widget_key]

    return container.selectbox(label, options, key=widget_key, on_change=remember,
                               format_func=lambda x: {"day": "Jour", "night": "Nuit"}.get(x, x))


def format_select(project: Project, container) -> str:
    options = list(project.formats)
    if st.session_state.get("selected_format") not in options:
        st.session_state.selected_format = project.execution.presets[0]
    st.session_state.active_format = st.session_state.selected_format

    def remember():
        st.session_state.selected_format = st.session_state.active_format

    return container.selectbox("Format du poster", options, key="active_format", on_change=remember)


def previews(project: Project) -> None:
    st.subheader("Visualiser avant d'exporter")
    a, b, c = st.columns(3)
    preset = format_select(project, a)
    theme = theme_select("Ambiance à visualiser", project, "preview_theme", b)
    quality = c.selectbox("Qualité de l'aperçu", ["faithful", "fast"],
                           format_func=lambda q: "Fidèle au relief final" if q == "faithful" else "Rapide (relief approximatif)")
    current_signature = signature(project, preset, theme)
    if st.button("Générer l'aperçu", type="primary", key="generate_preview"):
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
                            "signature": current_signature, "quality": quality, "preset": preset, "theme": theme,
                            "automatic_peaks": result.automatic_peaks})
            st.session_state.history = history[-6:]
            st.session_state.last_log = log
            st.session_state.last_time = result.elapsed_s
        except ERRORS as exc:
            st.error(str(exc))
    history = st.session_state.history
    latest = history[-1] if history else None
    if latest is not None:
        if latest["signature"] != current_signature:
            st.warning("L'aperçu affiché ne correspond plus aux réglages ou données actuels. Régénérez-le avant l'export.")
        if latest["quality"] == "fast":
            st.warning("Aperçu rapide : la grille horizontale est simplifiée. L'export final conserve la précision du projet.")
        st.caption(f"Dernier calcul : {st.session_state.last_time:.2f} s. {latest['label']}")
        st.image(latest["png"], width="stretch")
        zoom = st.slider("Zoom de détail", 1.0, 4.0, 1.0, 0.25)
        if zoom > 1:
            x = st.slider("Centre horizontal (%)", 0, 100, 50)
            y = st.slider("Centre vertical (%)", 0, 100, 50)
            with Image.open(BytesIO(latest["png"])) as image:
                w, h = image.size
                cw, ch = w / zoom, h / zoom
                left, top = (w - cw) * x / 100, (h - ch) * y / 100
                st.image(image.crop((left, top, left + cw, top + ch)), width="stretch")
        st.download_button("Télécharger l'aperçu", latest["png"], file_name=f"{project.poster.output_base}_preview.png",
                           mime="image/png")
    if len(history) >= 2:
        with st.expander("Comparer deux variantes"):
            for i, column in enumerate(st.columns(2)):
                with column:
                    selected = st.selectbox(f"Variante {'A' if i == 0 else 'B'}", range(len(history)),
                                             index=max(0, len(history) - 2 + i),
                                             format_func=lambda n: history[n]["label"])
                    st.image(history[selected]["png"], width="stretch")
                    if st.button("Reprendre ces réglages", key=f"restore_{i}"):
                        st.session_state.selected_format = history[selected]["preset"]
                        st.session_state.selected_theme = history[selected]["theme"]
                        replace_project(Project.model_validate(history[selected]["project"]), "Variante restauree.")
    with st.expander("Diagnostics du dernier rendu"):
        st.code(st.session_state.get("last_log", "Aucun rendu pour le moment."), language="text")
    st.caption("L'export utilise les réglages appliqués, jamais une ancienne image d'aperçu.")
    export_formats = st.multiselect("Fichiers finaux", ["svg", "pdf", "png"], default=project.execution.formats)
    can_export = latest is not None and latest["signature"] == current_signature and bool(export_formats)
    if st.button("Exporter la version finale", disabled=not can_export, key="export_final"):
        raw = project.model_dump()
        raw["execution"].update(presets=[preset], themes=[theme], mode="export", preview=False, formats=export_formats)
        try:
            with st.spinner("Export final en cours..."):
                result, log = capture_action(lambda: run(Project.model_validate(raw), st.session_state.project_file))
            st.session_state.last_log = log
            st.success(f"Export terminé dans {project.execution.outdir}")
            st.session_state.exports = {p.name: p.read_bytes() for p in result.outputs}
            st.session_state.export_signature = current_signature
        except ERRORS as exc:
            st.error(str(exc))
    downloads = st.session_state.get("exports", {}) if st.session_state.get("export_signature") == current_signature else {}
    for name, content in downloads.items():
        st.download_button(f"Télécharger {name}", content, file_name=name, key=f"download_{name}")


STEPS = ["Point de vue", "Cadrage et données", "Sommets et lieux", "Ambiance et texte", "Aperçu et export", "Avancé"]


def project_signature(project: Project) -> str:
    return key_for(project.model_dump(mode="json"))


def open_in_workshop(project: Project, path: Path) -> None:
    st.session_state.project_file = path.resolve()
    st.session_state.saved_signature = project_signature(project)
    st.session_state.history = []
    st.session_state.pop("exports", None)
    st.session_state.pop("guided_candidates", None)
    st.session_state.pop("selected_format", None)
    st.session_state.pop("selected_theme", None)
    st.session_state.home = False
    st.session_state.step = STEPS[0]
    replace_project(project, "Projet ouvert.")


def suggested_bbox(project: Project, near: bool = False) -> list[float]:
    observer = project.observer.model_copy(update={
        "max_dist_m": min(project.observer.max_dist_m, 15_000.0) if near else project.observer.max_dist_m,
    })
    tiles = required_tiles(project.model_copy(update={"observer": observer}))
    return [float(min(t[0] for t in tiles)), float(min(t[1] for t in tiles)),
            float(max(t[0] for t in tiles) + 1), float(max(t[1] for t in tiles) + 1)]


def home(template: Project, source: Path) -> None:
    st.subheader("Bienvenue dans l'atelier")
    st.write("Créez un panorama à partir d'un point de vue ou reprenez un projet existant.")
    new, existing = st.tabs(["Créer un poster", "Ouvrir un projet"])
    with new:
        with st.form("new_project"):
            target = st.text_input("Fichier du nouveau projet", str(source.parent.parent / "nouvelle-vue" / "project.yaml"))
            name = st.text_input("Nom du lieu", "Nouvelle vue")
            lat = st.number_input("Latitude du point de vue", value=template.observer.lat, format="%.6f", step=0.00001)
            lon = st.number_input("Longitude du point de vue", value=template.observer.lon, format="%.6f", step=0.00001)
            alt = st.number_input("Altitude de l'œil au-dessus du niveau de la mer (m)",
                                  value=template.observer.alt_m, help="Altitude du sol plus hauteur de l'observateur.")
            direction = st.number_input("Direction centrale (°)", min_value=0.0, max_value=360.0,
                                        value=(template.observer.az_start + template.observer.az_end) / 2)
            width = st.number_input("Largeur du panorama (°)", min_value=0.1, max_value=360.0,
                                    value=template.observer.az_end - template.observer.az_start)
            create = st.form_submit_button("Créer mon projet", type="primary")
        if create:
            try:
                target_path = Path(target).resolve()
                raw = clone_project(template, target_path, empty_landmarks=True).model_dump()
                raw["observer"].update(lat=lat, lon=lon, alt_m=alt, place_name=name,
                                       az_start=direction - width / 2, az_end=direction + width / 2)
                raw["poster"].update(title=name.upper(), output_base="panorama", accent_layers_km=[], max_auto=0)
                project = Project.model_validate(raw)
                raw["data"].update(peaks_bbox=suggested_bbox(project), near_bbox=suggested_bbox(project, near=True))
                project = Project.model_validate(raw)
                save_project(project, target_path)
                open_in_workshop(project, target_path)
            except ERRORS as exc:
                st.error(f"Création impossible : {exc}")
        st.caption("Le champ de vision ne peut pas encore traverser le nord.")
    with existing:
        with st.form("open_existing"):
            path = st.text_input("Fichier du projet existant", str(source))
            opened = st.form_submit_button("Ouvrir le projet", type="primary")
        if opened:
            try:
                open_in_workshop(load_project(Path(path)), Path(path))
            except ERRORS as exc:
                st.error(f"Ouverture impossible : {exc}")


def guided_sidebar(project: Project) -> None:
    with st.sidebar:
        st.header("Votre poster")
        st.caption(str(st.session_state.project_file))
        dirty = project_signature(project) != st.session_state.saved_signature
        st.caption("Modifications non enregistrées" if dirty else "Configuration enregistrée")
        st.caption("Appliquez chaque formulaire avant de changer d'étape.")
        st.radio("Étapes", STEPS, key="step")
        with st.expander("Enregistrer le projet"):
            with st.form("save_project"):
                target = st.text_input("Fichier de destination", str(st.session_state.project_file.with_name("edition.yaml")))
                overwrite = st.checkbox("Autoriser le remplacement du fichier existant")
                save_clicked = st.form_submit_button("Enregistrer les réglages")
            if save_clicked:
                try:
                    saved = save_project(project, Path(target), overwrite)
                    st.session_state.project_file = saved
                    st.session_state.saved_signature = project_signature(project)
                    st.success(f"Enregistré : {saved}")
                except ERRORS as exc:
                    st.error(str(exc))
        st.download_button("Télécharger la configuration", project_yaml(project), file_name="panorama.yaml",
                           mime="application/yaml")
        discard = st.checkbox("J'accepte de quitter sans enregistrer", disabled=not dirty)
        if st.button("Accueil : ouvrir ou créer un projet", disabled=dirty and not discard):
            st.session_state.home = True
            st.rerun()


def point_of_view(project: Project) -> None:
    st.subheader("1 · D'où regardez-vous ?")
    st.caption("L'altitude est celle de votre œil par rapport au niveau de la mer, pas la hauteur au-dessus du sol.")
    with st.form("point_of_view"):
        place = st.text_input("Nom du lieu affiché sur le poster", project.observer.place_name)
        lat = st.number_input("Latitude", value=project.observer.lat, format="%.6f", step=0.00001)
        lon = st.number_input("Longitude", value=project.observer.lon, format="%.6f", step=0.00001)
        alt = st.number_input("Altitude de l'œil (m)", value=project.observer.alt_m)
        apply = st.form_submit_button("Appliquer le point de vue")
    if apply:
        try:
            raw = project.model_dump()
            raw["observer"].update(place_name=place, lat=lat, lon=lon, alt_m=alt)
            replace_project(Project.model_validate(raw), "Point de vue appliqué. Vérifiez le cadrage et les données.")
        except ERRORS as exc:
            st.error(str(exc))


def framing(project: Project) -> None:
    st.subheader("2 · Que voulez-vous voir ?")
    st.caption("0° = nord, 90° = est, 180° = sud, 270° = ouest. L'est est à gauche du poster.")
    with st.form("framing"):
        direction = st.number_input("Direction centrale du regard (°)", min_value=0.0, max_value=360.0,
                                    value=(project.observer.az_start + project.observer.az_end) / 2)
        width = st.number_input("Largeur du panorama (°)", min_value=0.1, max_value=360.0,
                                value=project.observer.az_end - project.observer.az_start,
                                help="Élargir montre plus de paysage ; resserrer cadre une portion plus précise.")
        distance = st.number_input("Distance maximale visible (km)", min_value=0.1,
                                   value=project.observer.max_dist_m / 1000,
                                   help="Une portée plus grande nécessite davantage de données et de calcul.")
        apply = st.form_submit_button("Appliquer le cadrage")
    st.caption(f"Limites actuelles : {project.observer.az_start:g}° à gauche, {project.observer.az_end:g}° à droite.")
    if apply:
        try:
            updated = reframe(project, direction, width, distance)
            replace_project(updated, "Cadrage appliqué. Vérifiez la couverture des données et les repères.")
        except ERRORS as exc:
            st.error(f"{exc}. Le passage par le nord n'est pas encore pris en charge.")
    st.caption("Si la portée change, les strates sont adaptées ; certains accents peuvent être supprimés.")
    with st.expander("Préparer et vérifier les données"):
        st.write("Le relief et les repères proviennent de fichiers locaux. Les téléchargements sont explicites.")
        st.caption(f"Terrain : {project.data.dem_dir}")
        if st.button("Vérifier la couverture et les fichiers"):
            try:
                _, log = capture_action(lambda: validate_data(project))
                st.success(log)
            except ERRORS as exc:
                st.error(str(exc))
        if st.button("Proposer des zones OSM pour ce cadrage"):
            try:
                raw = project.model_dump()
                raw["data"].update(peaks_bbox=suggested_bbox(project), near_bbox=suggested_bbox(project, near=True))
                replace_project(Project.model_validate(raw), "Zones proposées appliquées. Les anciens extraits ne sont pas remplacés.")
            except ERRORS as exc:
                st.error(str(exc))
        st.caption(f"Zone de recherche sommets : {project.data.peaks_bbox} ; lieux proches : {project.data.near_bbox}")
        with st.form("osm_contact"):
            agent = st.text_input("Identification et contact pour OSM", project.data.user_agent,
                                  help="Exemple : nom-de-projet/1.0 (adresse de contact).")
            apply_contact = st.form_submit_button("Appliquer le contact")
        if apply_contact:
            try:
                raw = project.model_dump()
                raw["data"]["user_agent"] = agent
                replace_project(Project.model_validate(raw), "Contact appliqué.")
            except ERRORS as exc:
                st.error(str(exc))
        selection = st.selectbox("Données à télécharger", ["dem", "peaks", "near", "all"],
                                 format_func=lambda v: {"dem": "Relief", "peaks": "Sommets", "near": "Lieux proches", "all": "Tout"}[v])
        overwrite = st.checkbox("Remplacer les données existantes")
        st.caption("Le téléchargement transmet la zone concernée aux services de données. Le remplacement peut changer le rendu.")
        if st.button("Télécharger les données choisies"):
            try:
                with st.spinner("Téléchargement en cours..."):
                    _, log = capture_action(lambda: fetch_data(project, selection, overwrite))
                st.success(log or "Données préparées.")
            except ERRORS as exc:
                st.error(str(exc))
    with st.expander("Voir le résultat du cadrage"):
        previews(project)


def landmarks_workshop(project: Project) -> None:
    st.subheader("3 · Choisissez les sommets et les lieux")
    st.caption("Les positions sont calculées automatiquement. Un sommet choisi reste étiqueté même si le modèle "
               "le considère masqué ; un tracé différent le signale. Les estimations restent approximatives.")
    with st.expander("Éléments actuellement sélectionnés", expanded=True):
        labels = ([f"Sommet · {p.name}" for p in project.landmarks.peaks]
                  + [f"Lieu · {p.name}" for p in project.landmarks.near]
                  + [f"Site · {p.name}" for p in project.landmarks.fixed])
        if labels:
            selected = st.selectbox("Élément à retirer", range(len(labels)), format_func=lambda i: labels[i])
            if st.button("Retirer cet élément"):
                raw = project.model_dump()
                n_peaks = len(project.landmarks.peaks)
                n_near = len(project.landmarks.near)
                if selected < n_peaks:
                    removed = raw["landmarks"]["peaks"].pop(selected)
                    raw["landmarks"]["nudge_deg"].pop(removed["name"], None)
                    if removed["name"] not in raw["landmarks"]["excluded_peaks"]:
                        raw["landmarks"]["excluded_peaks"].append(removed["name"])
                elif selected < n_peaks + n_near:
                    raw["landmarks"]["near"].pop(selected - n_peaks)
                else:
                    raw["landmarks"]["fixed"].pop(selected - n_peaks - n_near)
                replace_project(Project.model_validate(raw), "Élément retiré.")
        else:
            st.info("Aucun élément sélectionné.")
        st.caption("Un sommet retiré est également exclu des ajouts automatiques.")
        automatic = st.checkbox("Ajouter aussi des sommets automatiquement", value=project.poster.max_auto > 0)
        if st.button("Appliquer le choix automatique"):
            raw = project.model_dump()
            raw["poster"]["max_auto"] = (project.poster.max_auto or 6) if automatic else 0
            replace_project(Project.model_validate(raw), "Choix des sommets automatiques appliqué.")
        history = st.session_state.history
        latest = history[-1] if history else None
        if latest and latest["signature"] == signature(project, latest["preset"], latest["theme"]):
            auto_peaks = latest.get("automatic_peaks", [])
            if auto_peaks:
                auto_peak = st.selectbox("Sommet ajouté automatiquement à retirer", auto_peaks)
                if st.button("Masquer ce sommet automatique"):
                    raw = project.model_dump()
                    if auto_peak not in raw["landmarks"]["excluded_peaks"]:
                        raw["landmarks"]["excluded_peaks"].append(auto_peak)
                    replace_project(Project.model_validate(raw), "Sommet automatique exclu. Régénérez l'aperçu.")
        elif project.poster.max_auto:
            st.caption("Générez un aperçu pour lister et retirer individuellement les sommets automatiques.")
    st.markdown("#### Rechercher ou proposer des éléments")
    query = st.text_input("Nom d'un sommet ou d'un lieu", help="Recherche sans distinction d'accents dans les données locales.")
    a, b, c = st.columns(3)
    if a.button("Rechercher localement"):
        try:
            if not query.strip():
                raise ValueError("Saisir un nom ou utiliser la proposition de sommets visibles.")
            st.session_state.guided_candidates = [(p, None) for p in local_candidates(project, query)]
            st.session_state.candidate_message = "Résultats locaux"
        except ERRORS as exc:
            st.error(str(exc))
    if b.button("Rechercher en ligne sur OSM"):
        try:
            with st.spinner("Recherche OSM..."):
                st.session_state.guided_candidates = [(p, None) for p in search_online(project, query)]
            st.session_state.candidate_message = "Résultats OSM en ligne"
        except ERRORS as exc:
            st.error(str(exc))
    st.caption("La recherche en ligne transmet le nom et la zone du panorama au service Overpass configuré.")
    if c.button("Proposer des sommets visibles"):
        try:
            peaks = [p for p in local_candidates(project) if p.kind == "sommet"]
            peaks.sort(key=lambda p: p.altitude if p.altitude is not None else -float("inf"), reverse=True)
            with st.spinner("Estimation du relief pour les 30 premiers sommets..."):
                estimates = estimate_visibility(project, peaks[:30])
            st.session_state.guided_candidates = [(p, visible) for p, visible in estimates if visible]
            st.session_state.candidate_message = "Sommets potentiellement visibles parmi les 30 plus hauts candidats locaux"
        except ERRORS as exc:
            st.error(str(exc))
    if "guided_candidates" in st.session_state:
        results = st.session_state.guided_candidates
        st.write(f"{st.session_state.candidate_message} : {len(results)} résultat(s).")
        if results:
            idx = st.selectbox("Choisir un résultat", range(len(results)), format_func=lambda i:
                f"{results[i][0].name} · {results[i][0].kind} · {results[i][0].distance_m / 1000:.1f} km · "
                f"{results[i][0].azimuth:.1f}° · {results[i][0].osm_id}"
                + (" · visibilité estimée" if results[i][1] else ""))
            point = results[idx][0]
            tier = st.radio("Importance du sommet", ["primary", "secondary"], horizontal=True,
                            format_func=lambda x: "Principal" if x == "primary" else "Secondaire") if point.kind == "sommet" else "primary"
            if st.button("Ajouter cet élément au poster"):
                try:
                    replace_project(select_candidate(project, point, tier), "Élément ajouté ; générez un aperçu.")
                except ERRORS as exc:
                    st.error(str(exc))


def style_workshop(project: Project) -> None:
    st.subheader("4 · Donnez son caractère au poster")
    theme_name = theme_select("Ambiance de départ", project, "style_theme")
    st.caption("Chaque ambiance conserve ses propres couleurs ; changer de choix ne les remplace pas.")
    theme = project.themes[theme_name]
    with st.form("style_workshop"):
        with st.container(border=True):
            st.markdown("#### Titre et présentation")
            title = st.text_input("Titre du poster", project.poster.title)
            cartouche = st.checkbox("Afficher le cartouche",
                                    value=theme.cartouche if project.execution.cartouche is None else project.execution.cartouche == "on",
                                    help="Ajoute l'encart d'informations au bas du poster.")
            silhouette = st.checkbox("Afficher la silhouette dans le pied de page",
                                     value=theme.footer_silhouette if project.execution.silhouette is None
                                     else project.execution.silhouette == "on")
        with st.container(border=True):
            st.markdown("#### Relief et atmosphère")
            auto = st.checkbox("Accentuation verticale automatique", value=project.poster.exaggeration is None)
            exaggeration = st.number_input("Accentuation verticale du relief", min_value=0.01,
                                           value=project.poster.exaggeration or 1.0,
                                           help="Une valeur plus élevée rend les montagnes plus hautes visuellement.")
            haze = st.number_input("Distance d'estompage des plans lointains (km)", min_value=0.01,
                                   value=project.poster.haze_length_km,
                                   help="Une distance plus courte estompe davantage les plans lointains.")
            light = st.slider("Intensité de la lumière sur le relief", 0.0, 1.0, float(theme.relief_light))
        with st.container(border=True):
            st.markdown("#### Couleurs principales")
            paper = st.color_picker("Fond du papier", theme.colors.paper)
            sky = st.color_picker("Ciel en haut", theme.colors.sky_top)
            near = st.color_picker("Relief proche", theme.colors.near)
            ink = st.color_picker("Texte principal", theme.colors.ink)
        apply = st.form_submit_button("Appliquer l'ambiance et le texte")
    if apply:
        try:
            raw = project.model_dump()
            raw["poster"].update(title=title, exaggeration=None if auto else exaggeration, haze_length_km=haze)
            raw["themes"][theme_name].update(cartouche=cartouche, footer_silhouette=silhouette, relief_light=light)
            if project.execution.cartouche is not None:
                raw["execution"]["cartouche"] = "on" if cartouche else "off"
            if project.execution.silhouette is not None:
                raw["execution"]["silhouette"] = "on" if silhouette else "off"
            raw["themes"][theme_name]["colors"].update(paper=paper, sky_top=sky, near=near, ink=ink)
            replace_project(Project.model_validate(raw), "Ambiance appliquée. Générez un nouvel aperçu.")
        except ERRORS as exc:
            st.error(str(exc))


def navigation(step: str) -> None:
    index = STEPS.index(step)
    left, right = st.columns(2)
    if index:
        left.button(f"← {STEPS[index - 1]}", on_click=lambda: st.session_state.update(step=STEPS[index - 1]),
                    key="previous_step")
    if index < len(STEPS) - 2:
        right.button(f"Continuer : {STEPS[index + 1]} →",
                     on_click=lambda: st.session_state.update(step=STEPS[index + 1]), key="next_step")


def main() -> None:
    st.set_page_config(page_title="panoPy - Atelier panorama", layout="wide")
    st.title("panoPy - Atelier panorama")
    st.caption("Créez, comparez et exportez votre panorama sur cette machine.")
    if "project" not in st.session_state:
        parser = argparse.ArgumentParser()
        parser.add_argument("--project", type=Path, default=Path("projects") / "cintegabelle" / "project.yaml")
        args, _ = parser.parse_known_args()
        try:
            st.session_state.project = load_project(args.project)
            st.session_state.project_file = args.project.resolve()
            st.session_state.home = True
            st.session_state.saved_signature = project_signature(st.session_state.project)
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
    for key, default in (("revision", 0), ("history", []), ("home", True), ("step", STEPS[0])):
        if key not in st.session_state:
            st.session_state[key] = default
    if "saved_signature" not in st.session_state:
        st.session_state.saved_signature = project_signature(st.session_state.project)
    notice = st.empty()
    if "notice" in st.session_state:
        notice.success(st.session_state.pop("notice"))
    project = st.session_state.project
    if st.session_state.home:
        home(project, st.session_state.project_file)
        return
    guided_sidebar(project)
    if st.session_state.step == STEPS[0]:
        point_of_view(project)
    elif st.session_state.step == STEPS[1]:
        framing(project)
    elif st.session_state.step == STEPS[2]:
        landmarks_workshop(project)
    elif st.session_state.step == STEPS[3]:
        style_workshop(project)
    elif st.session_state.step == STEPS[4]:
        previews(project)
    else:
        st.subheader("Réglages avancés")
        st.caption("Tous les paramètres restent disponibles ici ; les étapes précédentes couvrent les réglages courants.")
        configuration(project)
    navigation(st.session_state.step)


if __name__ == "__main__":
    main()
