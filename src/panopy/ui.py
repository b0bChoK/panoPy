from __future__ import annotations

import argparse
from contextlib import redirect_stdout
from dataclasses import dataclass, replace
from io import BytesIO, StringIO
from pathlib import Path
from time import monotonic

import pandas as pd
from PIL import Image
import requests
from rasterio.errors import RasterioError
import streamlit as st
import yaml

from panopy.cache import key_for
from panopy.config import Project, UniqueLoader, load_project, resolve_paths
from panopy.data import check_dem, fetch_data, required_tiles, validate_data
from panopy.engine import RENDER_LOCK, framing_relief, run
from panopy.guide import (Candidate, aligned_details, apply_landmark_rows, candidate_rows, contact_agent,
                          contact_parts, duplicate_format, estimate_visibility, landmark_rows, local_search,
                          places_cache, reframe, reproject_candidate, search_online, select_candidate, selected_peak_positions)
from panopy.mapping import map_deck
from panopy.preview import relief_image, sector_svg, style_sample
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
    "geocoder_url": "Service de recherche par nom (Nominatim)",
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
    "day": "Jour", "night": "Nuit", "primary": "Sommets principaux", "secondary": "Sommets secondaires",
    "auto": "Sommets automatiques", "near": "Lieux proches",
    "subtitle": "Sous-titre personnalisé", "subtitle_coordinates": "Coordonnées dans le sous-titre",
    "subtitle_altitude": "Altitude dans le sous-titre",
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
    label = name if path.startswith((".themes.", ".formats.")) and path.count(".") == 2 else LABELS.get(name, name)
    if path.startswith(".themes.") and path.count(".") == 2:
        label = {"day": "Jour", "night": "Nuit"}.get(name, name)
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
        if name == "light_dir":
            return st.radio(label, options, index=options.index(value), horizontal=True, key=key,
                            format_func=lambda v: "Depuis la gauche" if v == 1 else "Depuis la droite")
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
        ("peaks", ["name", "tier", "altitude_hint_m", "osm_id", "lat", "lon", "osm_alt_m", "force_display", "enabled"]),
        ("fixed", ["name", "lat", "lon", "alt_m", "tier", "enabled"]),
        ("near", ["name", "osm_id", "lat", "lon", "h_m", "ridge", "enabled"]),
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
            "enabled": st.column_config.CheckboxColumn("Afficher", default=True),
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
    st.rerun()


def configuration(project: Project) -> None:
    schema = Project.model_json_schema()
    definitions = schema["$defs"]
    raw = project.model_dump(mode="json")
    st.caption("L'échantillon suit les réglages valides du brouillon. Appliquer pour modifier le projet ; "
               "les calculs de terrain et l'enregistrement restent explicites.")
    with st.container():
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
        apply = st.button("Appliquer les reglages", type="primary")
    if apply:
        try:
            validated = resolve_paths(Project.model_validate(decode(raw)), st.session_state.project_file.parent)
            replace_project(validated, "Reglages appliques. Generer un nouvel apercu pour les visualiser.")
        except ERRORS as exc:
            st.error(str(exc))
    try:
        draft = resolve_paths(Project.model_validate(decode(raw)), st.session_state.project_file.parent)
        a, b = st.columns(2)
        preset = format_select(draft, a)
        theme = theme_select("Ambiance de l'échantillon avancé", draft, "advanced_theme", b)
        show_style_sample(draft, preset, theme)
    except ERRORS as exc:
        st.error(f"Brouillon invalide ; échantillon non actualisé : {exc}")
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

    return container.selectbox("Format du poster", options, key="active_format", on_change=remember,
                               format_func=lambda name: f"{name} · {project.formats[name].poster_cm[0]:g} × "
                               f"{project.formats[name].poster_cm[1]:g} cm")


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
            history[-1]["landmark_details"] = result.landmark_details
            history[-1]["landmark_signature"] = landmark_signature(project)
            history[-1]["terrain_signature"] = terrain_signature(project)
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
    diagnostics = st.expander("Diagnostics du dernier rendu")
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
    with diagnostics:
        st.code(st.session_state.get("last_log", "Aucun rendu pour le moment."), language="text")
    downloads = st.session_state.get("exports", {}) if st.session_state.get("export_signature") == current_signature else {}
    for name, content in downloads.items():
        st.download_button(f"Télécharger {name}", content, file_name=name, key=f"download_{name}")


STEPS = ["Point de vue et cadrage", "Sommets et lieux", "Ambiance et texte", "Aperçu et export", "Avancé"]


def project_signature(project: Project) -> str:
    return key_for(project.model_dump(mode="json"))


def open_in_workshop(project: Project, path: Path) -> None:
    st.session_state.project_file = path.resolve()
    st.session_state.saved_signature = project_signature(project)
    st.session_state.history = []
    st.session_state.pop("exports", None)
    st.session_state.pop("guided_candidates", None)
    for key in ("relief_preview", "search_cache", "live_error", "local_catalog", "local_map_point", "result_map_point"):
        st.session_state.pop(key, None)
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
        st.caption("Les réglages guidés sont appliqués à chaque modification. L'enregistrement reste explicite.")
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


def live_update(action) -> None:
    try:
        st.session_state.project = action()
        st.session_state.revision += 1
        st.session_state.pop("exports", None)
        st.session_state.pop("live_error", None)
    except ERRORS as exc:
        st.session_state.live_error = str(exc)


def terrain_signature(project: Project) -> str:
    observer = project.observer.model_dump()
    observer.pop("place_name")
    stamps = [(str(p), p.stat().st_size, p.stat().st_mtime_ns, p.stat().st_ctime_ns)
              for p in sorted(project.data.dem_dir.glob("*.tif"))]
    return key_for({"observer": observer, "files": stamps,
                    "poster": {k: getattr(project.poster, k) for k in
                               ("smooth_deg", "upsample", "layer_edges_km", "valley_pad_deg")}})


def landmark_signature(project: Project) -> str:
    paths = [project.data.peaks_file, project.data.near_file]
    return key_for({"terrain": terrain_signature(project), "landmarks": project.landmarks.model_dump(),
                    "osm": [(str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in paths if p.exists()],
                    "poster": {k: getattr(project.poster, k) for k in
                               ("max_auto", "show_secondary", "hidden_policy", "hidden_tol_deg", "visibility",
                                "peak_snap_radius_m", "hint_tol_m", "fill_gap_deg", "cand_prominence_deg")},
                    "visibility": project.execution.visibility})


def point_of_view(project: Project) -> None:
    st.subheader("1 · Point de vue et cadrage")
    controls, sketch = st.columns([2, 1])
    keys = {name: f"view_{st.session_state.revision}_{name}" for name in
            ("place", "lat", "lon", "alt", "direction", "width", "distance")}

    def changed():
        def update():
            values = {name: st.session_state[key] for name, key in keys.items()}
            raw = project.model_dump()
            raw["observer"].update(place_name=values["place"], lat=values["lat"], lon=values["lon"], alt_m=values["alt"])
            return reframe(Project.model_validate(raw), values["direction"], values["width"], values["distance"])
        live_update(update)

    with controls:
        st.text_input("Nom du lieu affiché sur le poster", project.observer.place_name, key=keys["place"], on_change=changed)
        a, b, c = st.columns(3)
        a.number_input("Latitude", value=project.observer.lat, min_value=-90.0, max_value=90.0,
                       format="%.6f", step=0.00001, key=keys["lat"], on_change=changed)
        b.number_input("Longitude", value=project.observer.lon, min_value=-180.0, max_value=180.0,
                       format="%.6f", step=0.00001, key=keys["lon"], on_change=changed)
        c.number_input("Altitude de l'œil (m)", value=project.observer.alt_m, key=keys["alt"], on_change=changed,
                       help="Altitude au-dessus du niveau de la mer, hauteur de l'observateur incluse.")
        st.number_input("Direction centrale du regard (°)", min_value=0.0, max_value=360.0,
                        value=(project.observer.az_start + project.observer.az_end) / 2,
                        key=keys["direction"], on_change=changed)
        st.number_input("Largeur du panorama (°)", min_value=0.1, max_value=360.0,
                        value=project.observer.az_end - project.observer.az_start, key=keys["width"], on_change=changed,
                        help="Élargir montre plus de paysage ; le passage par le nord n'est pas encore pris en charge.")
        st.number_input("Distance maximale visible (km)", min_value=project.observer.dist_step_m / 1000,
                        value=project.observer.max_dist_m / 1000, key=keys["distance"], on_change=changed)
        st.caption("0° = nord, 90° = est, 180° = sud, 270° = ouest. Les strates sont adaptées si la portée change.")
    with sketch:
        st.markdown("#### Secteur de vue")
        st.image(sector_svg(project), width="stretch")
        st.caption("Schéma local, toujours disponible hors ligne.")
    st.markdown("#### Carte du cadrage")
    map_view(project, "framing_map")
    with st.expander("Préparer les données de relief", expanded=True):
        st.caption(f"Terrain : {project.data.dem_dir}. Aucun fichier OSM requis à cette étape.")
        a, b = st.columns(2)
        if a.button("Vérifier les tuiles de relief"):
            try:
                files, _ = capture_action(lambda: check_dem(project))
                st.success(f"Couverture complète : {len(files)} tuile(s).")
            except ERRORS as exc:
                st.error(str(exc))
        overwrite = st.checkbox("Remplacer les tuiles existantes")
        if b.button("Télécharger le relief"):
            try:
                with st.spinner("Téléchargement des tuiles..."):
                    _, log = capture_action(lambda: fetch_data(project, "dem", overwrite))
                st.success(log or "Relief préparé.")
            except ERRORS as exc:
                st.error(str(exc))
    st.markdown("#### Aperçu du relief seul")
    st.caption("Le schéma ci-dessus est instantané ; l'échantillonnage du terrain reste déclenché explicitement.")
    if st.button("Calculer le relief du cadrage", key="framing_relief"):
        try:
            with st.spinner("Calcul du relief, sans recherche ni étiquettes..."):
                data, _ = capture_action(lambda: framing_relief(project, st.session_state.project_file))
            st.session_state.relief_preview = {"png": relief_image(data), "signature": terrain_signature(project)}
        except ERRORS as exc:
            st.error(str(exc))
    latest = st.session_state.get("relief_preview")
    if latest:
        if latest["signature"] != terrain_signature(project):
            st.warning("Le relief affiché correspond à l'ancien cadrage ou aux anciennes données. Recalculez-le.")
        st.image(latest["png"], width="stretch")
    else:
        st.info("Préparez les tuiles puis calculez le relief pour vérifier les montagnes dans ce cadrage.")


def osm_data(project: Project) -> None:
    with st.expander("Préparer les données de sommets et de lieux"):
        application, contact = contact_parts(project.data.user_agent)
        with st.form("osm_contact"):
            application = st.text_input("Nom de l'application ou du projet OSM", application,
                                        help="Exemple : Poster Pyrénées. Identifie les requêtes, pas le poster.")
            contact = st.text_input("Contact pour les services OSM", contact,
                                    help="Adresse de contact communiquée au service avec vos requêtes.")
            apply = st.form_submit_button("Appliquer l'identification OSM")
        if apply:
            try:
                raw = project.model_dump()
                raw["data"]["user_agent"] = contact_agent(application, contact)
                replace_project(Project.model_validate(raw), "Identification OSM appliquée.")
            except ERRORS as exc:
                st.error(str(exc))
        if st.button("Proposer des zones OSM pour ce cadrage"):
            try:
                raw = project.model_dump()
                raw["data"].update(peaks_bbox=suggested_bbox(project), near_bbox=suggested_bbox(project, near=True))
                replace_project(Project.model_validate(raw), "Zones OSM adaptées. Les extraits existants restent inchangés.")
            except ERRORS as exc:
                st.error(str(exc))
        st.caption(f"Sommets : {project.data.peaks_bbox} ; lieux proches : {project.data.near_bbox}")
        selection = st.selectbox("Données OSM à télécharger", ["peaks", "near"],
                                 format_func=lambda v: "Sommets" if v == "peaks" else "Lieux proches")
        overwrite = st.checkbox("Remplacer les extraits OSM existants")
        if st.button("Télécharger les données OSM"):
            try:
                with st.spinner("Téléchargement OSM..."):
                    _, log = capture_action(lambda: fetch_data(project, selection, overwrite))
                st.success(log or "Données OSM préparées.")
            except ERRORS as exc:
                st.error(str(exc))
        if st.button("Vérifier les données pour le poster complet"):
            try:
                _, log = capture_action(lambda: validate_data(project))
                st.success(log)
            except ERRORS as exc:
                st.error(str(exc))


def map_view(project: Project, key: str, point: Candidate | None = None) -> None:
    basemap = st.checkbox("Afficher le fond de carte en ligne", key=key + "_basemap",
                          help="Charge des cartes CARTO / OpenStreetMap dans le navigateur. Facultatif hors ligne.")
    try:
        st.pydeck_chart(map_deck(project, point, basemap=basemap), key=key, height=360)
    except ERRORS as exc:
        st.warning(f"Carte indisponible : {exc}. Le schéma de cadrage et les coordonnées restent utilisables.")
    st.caption("Secteur et repères calculés localement. Si le fond de carte ne charge pas, désactivez-le : "
               "les contours et coordonnées restent disponibles, sans bloquer l'atelier. "
               "Fond : © OpenStreetMap contributors, © CARTO.")


def online_results(project: Project, query: str):
    cache = st.session_state.get("search_cache", {})
    key = key_for({"observer": project.observer.model_dump(), "url": project.data.geocoder_url, "query": query.casefold()})
    now = monotonic()
    if key in cache and now - cache[key][0] < 600:
        return cache[key][1]
    if now - st.session_state.get("last_online_request", -100) < 5:
        raise ValueError("Attendre cinq secondes entre deux recherches OSM en ligne.")
    st.session_state.last_online_request = now
    result = search_online(project, query)
    cache[key] = (now, result)
    st.session_state.search_cache = dict(list(cache.items())[-30:])
    return result


def search_landmarks(project: Project, query: str, online: bool, enrich: bool = False) -> None:
    try:
        query = query.strip()
        if not query:
            raise ValueError("Saisir un nom ou utiliser la proposition de sommets visibles.")
        local, missing = local_search(project, query)
        if missing:
            st.warning("Extraits locaux absents : " + ", ".join(missing))
        st.session_state.guided_candidates = [(p, None) for p in local]
        st.session_state.pop("candidate_visibility_signature", None)
        st.session_state.candidate_message = "Résultats locaux"
        if online and (not local or enrich):
            try:
                with st.spinner("Recherche complémentaire sur OSM..."):
                    remote = online_results(project, query)
                merged = {p.osm_id: p for p in [*local, *remote]}
                st.session_state.guided_candidates = [(p, None) for p in merged.values()]
                st.session_state.candidate_message = "Résultats locaux et Nominatim (OSM)"
            except ERRORS as exc:
                st.error(f"Recherche en ligne impossible ; résultats locaux conservés. {exc}")
    except ERRORS as exc:
        st.error(str(exc))


def local_catalog(project: Project) -> tuple[list[Candidate], list[str]]:
    paths = [project.data.peaks_file, project.data.near_file, places_cache(project)]
    key = key_for({"observer": project.observer.model_dump(),
                   "files": [(str(p), p.stat().st_mtime_ns, p.stat().st_size, p.stat().st_ctime_ns)
                             for p in paths if p.exists()]})
    previous = st.session_state.get("local_catalog")
    if not previous or previous["key"] != key:
        points, missing = local_search(project, include_unnamed=True, within_view=False)
        st.session_state.local_catalog = {"key": key, "points": points, "missing": missing}
    previous = st.session_state.local_catalog
    return previous["points"], previous["missing"]


def candidate_table(project: Project, results: list[tuple[Candidate, bool | None]], details: list[dict],
                    key: str) -> Candidate | None:
    results = [(reproject_candidate(project, point), visible) for point, visible in results]
    catalog, _ = local_catalog(project)
    selected = selected_peak_positions(project, catalog, details)
    frame = pd.DataFrame(candidate_rows(results, selected))
    selection = st.dataframe(
        frame, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row", key=key,
        column_order=["name", "kind", "altitude", "distance_km", "gap", "nearest", "lat", "lon",
                      "visibility", "azimuth", "altitude_source", "in_view", "osm_id"],
        column_config={"osm_id": "Identifiant OSM", "name": "Nom", "kind": "Type", "altitude": st.column_config.NumberColumn(
            "Altitude (m)", format="%.0f"), "altitude_source": "Source altitude",
            "lat": st.column_config.NumberColumn("Latitude", format="%.6f"),
            "lon": st.column_config.NumberColumn("Longitude", format="%.6f"),
            "distance_km": st.column_config.NumberColumn("Distance (km)", format="%.1f"),
            "azimuth": st.column_config.NumberColumn("Direction (°)", format="%.2f"),
            "in_view": st.column_config.CheckboxColumn("Dans le cadrage"), "visibility": "Visibilité",
            "nearest": "Sommet sélectionné le plus proche", "gap": st.column_config.NumberColumn(
                "Écart angulaire (°)", format="%.2f")})
    st.caption("Sélectionnez une ligne pour l'ajouter ou la voir sur la carte. Un petit écart angulaire "
               "signale un risque de chevauchement, pas une collision certaine. L'altitude vient d'OSM ou du MNT indiqué.")
    indices = selection.selection.rows
    return results[indices[0]][0] if indices else results[0][0] if len(results) == 1 else None


def candidate_actions(project: Project, point: Candidate | None, key: str) -> None:
    if point is None:
        st.info("Sélectionnez un élément dans le tableau.")
        return
    name = st.text_input("Nom à afficher sur le poster", point.name, key=key + "_name_" + point.osm_id)
    tier = st.radio("Importance du sommet", ["primary", "secondary"], horizontal=True,
                    format_func=lambda x: "Principal" if x == "primary" else "Secondaire",
                    key=key + "_tier") if point.kind == "sommet" else "primary"
    a, b = st.columns(2)
    if a.button("Ajouter cet élément au poster", key=key + "_add", disabled=not point.in_view):
        try:
            replace_project(select_candidate(project, replace(point, name=name), tier),
                            "Élément ajouté. Les résultats de recherche sont conservés.")
        except ERRORS as exc:
            st.error(str(exc))
    if not point.in_view:
        st.caption("Cet élément est hors du cadrage : modifiez l'orientation ou la portée pour l'ajouter.")
    if b.button("Voir l'emplacement sur la carte", key=key + "_map"):
        st.session_state[key + "_map_point"] = point
    mapped = st.session_state.get(key + "_map_point")
    if mapped:
        st.caption(f"{mapped.name} · latitude {mapped.lat:.6f} · longitude {mapped.lon:.6f}")
        map_view(project, key + "_map_view", mapped)


def local_database(project: Project, details: list[dict]) -> None:
    with st.expander("Avancé : explorer tous les éléments de la base locale"):
        points, missing = local_catalog(project)
        if missing:
            st.warning("Extraits locaux absents : " + ", ".join(missing))
        st.caption("Inclut les objets sans nom et les lieux trouvés en ligne puis conservés localement.")
        query = st.text_input("Filtrer la base locale", key="local_filter")
        category = st.selectbox("Types à explorer", ["Tous", "Sommets", "Lieux", "Sites et stations"], key="local_kind")
        in_view = st.checkbox("Limiter la base locale au cadrage actuel", value=True, key="local_in_view")
        filtered = [p for p in points if query.casefold() in p.name.casefold()
                    and (not in_view or p.in_view) and
                    (category == "Tous" or p.kind == "sommet" and category == "Sommets"
                     or p.kind == "lieu" and category == "Lieux"
                     or p.kind in ("site", "ski") and category == "Sites et stations")]
        st.write(f"{len(filtered)} élément(s).")
        if filtered:
            key = "local_table_" + key_for([(p.osm_id, p.name) for p in filtered])
            point = candidate_table(project, [(p, None) for p in filtered], details, key)
            candidate_actions(project, point, "local")


def landmarks_workshop(project: Project) -> None:
    st.subheader("2 · Sommets et lieux")
    st.caption("Les positions sont calculées automatiquement. Les estimations de visibilité restent approximatives.")
    osm_data(project)
    st.markdown("#### Tous les repères du poster")
    history = st.session_state.history
    latest = history[-1] if history else None
    details = aligned_details(project, latest.get("landmark_details", [])) if latest and (
        latest.get("terrain_signature") == terrain_signature(project)) else []
    if details and latest.get("landmark_signature") != landmark_signature(project):
        st.caption("Positions issues du dernier calcul. La liste automatique sera réévaluée au prochain aperçu complet.")
    rows = landmark_rows(project, details)
    if rows:
        key = f"overview_{st.session_state.revision}"
        frame = pd.DataFrame([dict(row, remove=False) for row in rows])

        def edited():
            updated = [dict(row) for row in rows]
            for index, changes in st.session_state[key]["edited_rows"].items():
                updated[int(index)].update(changes)
            live_update(lambda: apply_landmark_rows(project, [r for r in updated if not r.get("remove")], details))

        st.data_editor(frame, hide_index=True, width="stretch", key=key, on_change=edited,
                       disabled=["key", "name", "source", "status", "distance_km", "azimuth"],
                       column_config={"key": None, "enabled": st.column_config.CheckboxColumn("Afficher"),
                                      "name": "Nom", "category": st.column_config.SelectboxColumn(
                                          "Catégorie", options=["Sommet", "Lieu", "Site", "Station de ski"], required=True),
                                      "importance": st.column_config.SelectboxColumn(
                                          "Importance (sommets)", options=["Principal", "Secondaire", "Non applicable"], required=True),
                                      "source": "Origine", "status": "Visibilité",
                                      "distance_km": st.column_config.NumberColumn("Distance (km)", format="%.1f"),
                                      "azimuth": st.column_config.NumberColumn("Direction (°)", format="%.1f"),
                                      "remove": st.column_config.CheckboxColumn("Retirer")})
        st.caption("Afficher masque sans perdre le repère ; Retirer le supprime. Un sommet automatique modifié devient "
                   "une sélection persistante. Changer vers Sommet nécessite aussi de choisir son importance.")
    else:
        st.info("Aucun repère sélectionné. Recherchez un nom ci-dessous.")
    auto_key = f"auto_peaks_{st.session_state.revision}"

    def automatic_changed():
        raw = project.model_dump()
        raw["poster"]["max_auto"] = (project.poster.max_auto or 6) if st.session_state[auto_key] else 0
        live_update(lambda: Project.model_validate(raw))

    st.checkbox("Ajouter aussi des sommets automatiquement", value=project.poster.max_auto > 0,
                key=auto_key, on_change=automatic_changed)
    if project.poster.max_auto and not details:
        st.caption("Générez un aperçu complet à l'étape Aperçu et export pour connaître les sommets ajoutés automatiquement.")
    st.markdown("#### Rechercher ou proposer des éléments")
    query = st.text_input("Nom d'un sommet ou d'un lieu", key="landmark_query",
                          help="Recherche locale sans distinction d'accents ; les homonymes sont présentés séparément.")
    online = st.checkbox("Autoriser la recherche OSM en ligne si aucun résultat local", key="allow_online")
    st.caption("Hors ligne, laissez cette option décochée. En ligne, le nom recherché, la zone et le contact sont "
               "transmis à Nominatim (OSM). Aucun appel à chaque frappe. "
               "Données © OpenStreetMap contributors. Une requête par seconde au maximum, résultats mis en cache.")
    st.caption("[Conditions d'utilisation de Nominatim](https://operations.osmfoundation.org/policies/nominatim/). "
               "La recherche exhaustive utilise uniquement la base locale, jamais ce service.")
    st.caption("Pour les noms, utilisez l'orthographe du lieu : « Peyragudes » est la station ; "
               "« Peyragude » peut désigner un homonyme. Nominatim n'est pas un service d'autocomplétion.")
    a, b, c = st.columns(3)
    if a.button("Rechercher"):
        search_landmarks(project, query, online)
    if b.button("Compléter les résultats en ligne", disabled=not online):
        search_landmarks(project, query, online, enrich=True)
    if c.button("Proposer des sommets visibles"):
        try:
            points, missing = local_catalog(project)
            if missing:
                st.warning("Extraits locaux absents : " + ", ".join(missing))
            peaks = [p for p in points if p.kind == "sommet" and p.in_view]
            peaks.sort(key=lambda p: p.altitude if p.altitude is not None else -float("inf"), reverse=True)
            progress = st.progress(0.0, text=f"Estimation de {len(peaks)} sommets locaux...")
            with st.spinner("Estimation de tous les sommets locaux du cadrage..."):
                estimates = estimate_visibility(project, peaks,
                                                 lambda done, total: progress.progress(done / total,
                                                                                      text=f"{done} / {total} sommets"))
            progress.empty()
            st.session_state.guided_candidates = [(p, visible) for p, visible in estimates if visible]
            st.session_state.candidate_visibility_signature = terrain_signature(project)
            st.session_state.candidate_message = f"Sommets potentiellement visibles parmi les {len(peaks)} sommets locaux examinés"
        except ERRORS as exc:
            st.error(str(exc))
    if "guided_candidates" in st.session_state:
        results = st.session_state.guided_candidates
        if st.session_state.get("candidate_visibility_signature") not in (None, terrain_signature(project)):
            st.warning("La visibilité a été estimée pour l'ancien cadrage ou terrain. Relancez la proposition.")
            results = [(point, None) for point, _ in results]
        st.write(f"{st.session_state.candidate_message} : {len(results)} résultat(s).")
        if results:
            table_key = "results_table_" + key_for([(p.osm_id, p.name) for p, _ in results])
            point = candidate_table(project, results, details, table_key)
            candidate_actions(project, point, "result")
        else:
            st.info("Aucun résultat dans le cadrage. Vérifiez l'orthographe ou explorez la base locale ci-dessous.")
    local_database(project, details)


def custom_formats(project: Project) -> None:
    with st.expander("Créer un format personnalisé"):
        st.caption("Duplique une mise en page en conservant marges, tailles de texte et positions. "
                   "Les dimensions trop petites sont refusées ; les détails sont réglables dans Avancé.")
        with st.form("custom_format"):
            source = st.selectbox("Mise en page de départ", list(project.formats))
            name = st.text_input("Nom du nouveau format")
            width = st.number_input("Largeur du nouveau format (cm)", min_value=1.0, value=60.0)
            height = st.number_input("Hauteur du nouveau format (cm)", min_value=1.0, value=30.0)
            create = st.form_submit_button("Dupliquer ce format")
        if create:
            try:
                updated = duplicate_format(project, source, name, width, height)
                st.session_state.selected_format = name.strip()
                replace_project(updated, "Format personnalisé créé. Vérifiez son échantillon et sa mise en page.")
            except ERRORS as exc:
                st.error(str(exc))


def style_workshop(project: Project) -> None:
    st.subheader("3 · Ambiance, textes et mise en page")
    theme_name = theme_select("Ambiance de départ", project, "style_theme")
    preset = format_select(project, st)
    custom_formats(project)
    st.caption("Chaque ambiance conserve ses propres couleurs ; changer de choix ne les remplace pas.")
    theme = project.themes[theme_name]
    keys = {name: f"style_{st.session_state.revision}_{theme_name}_{name}" for name in
            ("title", "subtitle_auto", "subtitle", "coordinates", "altitude", "credit", "cartouche", "silhouette",
             "auto", "exaggeration", "haze", "light", "light_dir", "paper", "sky", "near", "ink")}

    def changed():
        def update():
            values = {name: st.session_state[key] for name, key in keys.items()}
            raw = project.model_dump()
            raw["poster"].update(title=values["title"], subtitle=None if values["subtitle_auto"] else values["subtitle"],
                                 subtitle_coordinates=values["coordinates"], subtitle_altitude=values["altitude"],
                                 data_credit=values["credit"], exaggeration=None if values["auto"] else values["exaggeration"],
                                 haze_length_km=values["haze"])
            raw["themes"][theme_name].update(cartouche=values["cartouche"], footer_silhouette=values["silhouette"],
                                             relief_light=values["light"], light_dir=values["light_dir"])
            for key, value in (("cartouche", values["cartouche"]), ("silhouette", values["silhouette"])):
                if raw["execution"][key] is not None:
                    raw["execution"][key] = "on" if value else "off"
            raw["themes"][theme_name]["colors"].update(paper=values["paper"], sky_top=values["sky"],
                                                       near=values["near"], ink=values["ink"])
            return Project.model_validate(raw)
        live_update(update)

    with st.container(border=True):
        st.markdown("#### Textes et présentation")
        st.text_input("Titre du poster", project.poster.title, key=keys["title"], on_change=changed)
        st.checkbox("Sous-titre automatique depuis le nom du lieu", value=project.poster.subtitle is None,
                    key=keys["subtitle_auto"], on_change=changed)
        st.text_input("Sous-titre personnalisé", project.poster.subtitle if project.poster.subtitle is not None
                      else f"Vue depuis {project.observer.place_name}", disabled=project.poster.subtitle is None,
                      key=keys["subtitle"], on_change=changed)
        a, b = st.columns(2)
        a.checkbox("Afficher les coordonnées dans le sous-titre", value=project.poster.subtitle_coordinates,
                   key=keys["coordinates"], on_change=changed)
        b.checkbox("Afficher l'altitude dans le sous-titre", value=project.poster.subtitle_altitude,
                   key=keys["altitude"], on_change=changed)
        st.text_input("Crédits des données", project.poster.data_credit, key=keys["credit"], on_change=changed,
                      help="Conservez les mentions requises par les fournisseurs de données.")
        st.checkbox("Afficher le cartouche", value=theme.cartouche if project.execution.cartouche is None
                    else project.execution.cartouche == "on", key=keys["cartouche"], on_change=changed)
        st.checkbox("Afficher la silhouette dans le pied de page", value=theme.footer_silhouette
                    if project.execution.silhouette is None else project.execution.silhouette == "on",
                    key=keys["silhouette"], on_change=changed)
    with st.container(border=True):
        st.markdown("#### Relief et atmosphère")
        st.checkbox("Accentuation verticale automatique", value=project.poster.exaggeration is None,
                    key=keys["auto"], on_change=changed)
        st.number_input("Accentuation verticale du relief", min_value=0.01, value=project.poster.exaggeration or 1.0,
                        disabled=project.poster.exaggeration is None, key=keys["exaggeration"], on_change=changed)
        st.number_input("Distance d'estompage des plans lointains (km)", min_value=0.01,
                        value=project.poster.haze_length_km, key=keys["haze"], on_change=changed)
        st.slider("Intensité de la lumière sur le relief", 0.0, 1.0, float(theme.relief_light),
                  key=keys["light"], on_change=changed)
        st.radio("Direction de la lumière", [1, -1], index=0 if theme.light_dir == 1 else 1, horizontal=True,
                 format_func=lambda x: "Depuis la gauche" if x == 1 else "Depuis la droite",
                 key=keys["light_dir"], on_change=changed, help="Éclairage artistique, pas une orientation solaire.")
    with st.container(border=True):
        st.markdown("#### Couleurs principales")
        for name, label, value in (("paper", "Fond du papier", theme.colors.paper), ("sky", "Ciel en haut", theme.colors.sky_top),
                                   ("near", "Relief proche", theme.colors.near), ("ink", "Texte principal", theme.colors.ink)):
            st.color_picker(label, value, key=keys[name], on_change=changed)
    show_style_sample(project, preset, theme_name)


def show_style_sample(project: Project, preset: str, theme_name: str) -> None:
    st.markdown("#### Échantillon de style — actualisé automatiquement")
    st.caption("Le vrai compositeur dessine un relief fictif et des étiquettes d'exemple, sans lire de terrain ni d'OSM. "
               "Cet échantillon ne valide pas le cadrage ni la visibilité. Les réglages détaillés restent dans Avancé.")
    try:
        sample_key = key_for({"project": project.model_dump(mode="json"), "preset": preset, "theme": theme_name})
        previous = st.session_state.get("style_sample")
        if not previous or previous["key"] != sample_key:
            png, _ = capture_action(lambda: style_sample(project, preset, theme_name))
            st.session_state.style_sample = {"key": sample_key, "png": png}
        st.image(st.session_state.style_sample["png"], width="stretch")
    except ERRORS as exc:
        st.error(f"Échantillon indisponible : {exc}")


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
        landmarks_workshop(project)
    elif st.session_state.step == STEPS[2]:
        style_workshop(project)
    elif st.session_state.step == STEPS[3]:
        previews(project)
    else:
        st.subheader("Réglages avancés")
        st.caption("Tous les paramètres restent disponibles ici ; les étapes précédentes couvrent les réglages courants.")
        configuration(project)
    if st.session_state.get("live_error"):
        st.error("Modification non appliquée ; les derniers réglages valides sont conservés. "
                 + st.session_state.live_error)
    navigation(st.session_state.step)


if __name__ == "__main__":
    main()
