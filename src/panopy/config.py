from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator
import yaml

Number = Annotated[float, Field(strict=True)]
Positive = Annotated[Number, Field(gt=0)]
NonNegative = Annotated[Number, Field(ge=0)]
Count = Annotated[StrictInt, Field(ge=0)]
PositiveInt = Annotated[StrictInt, Field(gt=0)]
Text = Annotated[str, Field(strict=True, min_length=1)]
Color = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]
Unit = Annotated[Number, Field(ge=0, le=1)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Observer(Model):
    lat: Annotated[Number, Field(ge=-90, le=90)]
    lon: Annotated[Number, Field(ge=-180, le=180)]
    alt_m: Number
    az_start: Annotated[Number, Field(ge=0, lt=360)]
    az_end: Annotated[Number, Field(gt=0, le=360)]
    az_step: Positive
    max_dist_m: Positive
    dist_step_m: Positive
    refraction_k: Annotated[Number, Field(ge=0, lt=1)]
    earth_radius_m: Positive
    place_name: Text
    dpi: PositiveInt

    @model_validator(mode="after")
    def check_grid(self):
        if self.az_end <= self.az_start:
            raise ValueError("az_end doit depasser az_start (champ traversant le nord non pris en charge)")
        if self.az_step > self.az_end - self.az_start:
            raise ValueError("la grille doit contenir au moins deux azimuts")
        if self.dist_step_m > self.max_dist_m:
            raise ValueError("dist_step_m doit etre <= max_dist_m")
        return self


class Sector(Model):
    name: Text
    az_min: Number
    az_max: Number
    position: Literal["top", "bottom"]

    @model_validator(mode="after")
    def check_bounds(self):
        if not 0 <= self.az_min < self.az_max <= 360:
            raise ValueError("secteur : 0 <= az_min < az_max <= 360 requis")
        return self


class Peak(Model):
    name: Text
    tier: Literal["primary", "secondary"]
    altitude_hint_m: Number | None
    osm_id: Annotated[str, Field(pattern=r"^(node|way|relation)/[0-9]+$")] | None = None
    lat: Annotated[Number, Field(ge=-90, le=90)] | None = None
    lon: Annotated[Number, Field(ge=-180, le=180)] | None = None
    osm_alt_m: Number | None = None
    force_display: StrictBool = False
    enabled: StrictBool = True

    @model_validator(mode="after")
    def check_selected_location(self):
        if (self.lat is None) != (self.lon is None):
            raise ValueError("sommet : lat et lon doivent etre fournis ensemble")
        return self


class FixedPoint(Model):
    name: Text
    lat: Annotated[Number, Field(ge=-90, le=90)]
    lon: Annotated[Number, Field(ge=-180, le=180)]
    alt_m: Number
    tier: Literal["ski", "site", "place"]
    enabled: StrictBool = True


class NearPoint(Model):
    name: Text
    osm_id: Annotated[str, Field(pattern=r"^(node|way|relation)/[0-9]+$")] | None = None
    lat: Annotated[Number, Field(ge=-90, le=90)] | None = None
    lon: Annotated[Number, Field(ge=-180, le=180)] | None = None
    h_m: Number = 0.0
    ridge: StrictBool = False
    enabled: StrictBool = True

    @model_validator(mode="after")
    def check_location(self):
        if (self.lat is None) != (self.lon is None):
            raise ValueError("lat et lon doivent etre fournis ensemble")
        if (self.osm_id is not None) == (self.lat is not None):
            raise ValueError("fournir soit osm_id, soit lat/lon")
        return self


class Landmarks(Model):
    sectors: list[Sector]
    peaks: list[Peak]
    fixed: list[FixedPoint]
    near: list[NearPoint]
    nudge_deg: dict[Text, Number]
    excluded_peaks: list[Text] = []

    @model_validator(mode="after")
    def check_names(self):
        names = [p.name for p in self.peaks]
        if len(set(names)) != len(names):
            raise ValueError("noms de sommets dupliques")
        if set(self.nudge_deg) - set(names):
            raise ValueError("nudge_deg doit referencer un sommet declare")
        return self


class Poster(Model):
    exaggeration: Positive | None
    valley_pad_deg: NonNegative
    layer_edges_km: Annotated[list[NonNegative], Field(min_length=2)]
    accent_layers_km: list[tuple[NonNegative, Positive]]
    accent_fade_deg: Positive
    near_snap: StrictBool
    smooth_deg: NonNegative
    upsample: PositiveInt
    haze_length_km: Positive
    mist_depth_cm: Positive
    mist_strength: Unit
    relief_depth_cm: Positive
    relief_smooth: NonNegative
    echo_n: Count
    echo_gap_cm: NonNegative
    label_gap_cm: NonNegative
    label_name_alt_gap_cm: NonNegative
    label_pad_cm: NonNegative
    show_secondary: StrictBool
    hidden_tol_deg: NonNegative
    hidden_policy: Literal["keep", "drop_secondary", "drop"]
    visibility: Literal["silhouette", "layers"]
    peak_snap_radius_m: NonNegative
    hint_tol_m: NonNegative
    cand_prominence_deg: NonNegative
    fill_gap_deg: Positive
    max_auto: Count
    compass_step_deg: Positive
    compass_minor_deg: Positive
    compass_show_degrees: StrictBool
    cartouche: StrictBool
    footer_silhouette: StrictBool
    title_rule: StrictBool
    serif: Annotated[list[Text], Field(min_length=1)]
    sans: Annotated[list[Text], Field(min_length=1)]
    title: Text
    subtitle: str | None = None
    subtitle_coordinates: StrictBool = True
    subtitle_altitude: StrictBool = True
    data_credit: Text
    output_base: Annotated[str, Field(pattern=r"^[\w.-]+$")]

    @model_validator(mode="after")
    def check_layers(self):
        edges = self.layer_edges_km
        if edges[0] != 0 or any(a >= b for a, b in zip(edges, edges[1:])):
            raise ValueError("layer_edges_km doit partir de 0 et etre strictement croissant")
        for lo, hi in self.accent_layers_km:
            if lo >= hi or lo not in edges or hi not in edges:
                raise ValueError("les bornes accent_layers_km doivent correspondre aux strates")
        if abs(self.compass_step_deg / 22.5 - round(self.compass_step_deg / 22.5)) > 1e-8:
            raise ValueError("compass_step_deg doit etre un multiple de 22.5")
        if self.output_base in (".", ".."):
            raise ValueError("output_base doit etre un nom de fichier")
        return self


class Margins(Model):
    left: NonNegative
    right: NonNegative
    bottom: NonNegative
    top: NonNegative


class Format(Model):
    poster_cm: tuple[Positive, Positive]
    margins_cm: Margins
    strip_cm: NonNegative
    sector_headroom_cm: NonNegative
    exaggeration_max: Positive
    font_scale: Positive
    fan_cm: NonNegative
    title_size: Positive
    title_y_cm: NonNegative
    sub_y_cm: NonNegative
    legend_y_cm: NonNegative
    legend_width_cm: Positive
    cartouche_cm: tuple[Number, Number, Positive]
    footer_sil_cm: tuple[Number, Number, Positive, Positive]

    @model_validator(mode="after")
    def check_space(self):
        width, height = self.poster_cm
        m = self.margins_cm
        if m.left + m.right >= width:
            raise ValueError("les marges occupent toute la largeur")
        if m.bottom + m.top + self.strip_cm + self.sector_headroom_cm + self.fan_cm >= height:
            raise ValueError("marges et bandeaux ne laissent pas de place au relief")
        if any(y >= height for y in (self.title_y_cm, self.sub_y_cm, self.legend_y_cm)):
            raise ValueError("titre, sous-titre et legende doivent rester dans la hauteur du poster")
        cx, cy, ch = self.cartouche_cm
        fx, fy, fw, fh = self.footer_sil_cm
        if not (0 <= cx <= width and 0 <= cy and cy + ch <= height
                and 0 <= fx and fx + fw <= width and 0 <= fy and fy + fh <= height
                and self.legend_width_cm <= width - m.left - m.right):
            raise ValueError("cartouche, silhouette ou legende hors du format")
        return self


class Palette(Model):
    paper: Color
    frame: Color
    sky_top: Color
    sky_mid: Color
    sky_horizon: Color
    glow: Color
    haze: Color
    near: Color
    rim: Color
    light: Color
    shade: Color
    ground: Color
    ground_bottom: Color
    ink: Color
    ink2: Color
    ski: Color
    site: Color
    sector: Color
    cream: Color
    accent: Color
    title: Color


class Theme(Model):
    colors: Palette
    relief_light: Unit
    light_dir: Literal[-1, 1]
    relief_smooth: NonNegative | None = None
    glow_az: Number
    glow_width_deg: Positive
    glow_strength: Unit
    glow_height_cm: Positive
    glow_smooth: NonNegative
    accent_alpha: Unit
    accent_lw: NonNegative
    accent_halo: Unit
    cartouche: StrictBool
    footer_silhouette: StrictBool
    stars: Count
    grain: StrictBool
    grain_strength: NonNegative
    grain_rgb: Annotated[StrictInt, Field(ge=0, le=255)]
    stars_seed: Count = 11
    grain_seed: Count = 7


class LabelStyle(Model):
    fam: Literal["serif", "sans"]
    size: Positive
    weight: Literal["normal", "semibold", "bold", "light", "medium"]
    style: Literal["normal", "italic", "oblique"]
    color: Literal["paper", "frame", "sky_top", "sky_mid", "sky_horizon", "glow", "haze",
                   "near", "rim", "light", "shade", "ground", "ground_bottom", "ink", "ink2",
                   "ski", "site", "sector", "cream", "accent", "title"]
    alt_size: Positive
    stem_lw: NonNegative


class Typography(Model):
    labels: dict[Literal["primary", "secondary", "ski", "site", "near", "auto"], LabelStyle]
    markers: dict[Literal["ski", "site", "near"], Literal["D", "^", "o", "s", "v", "*", "+", "x"]]

    @model_validator(mode="after")
    def check_labels(self):
        if set(self.labels) != {"primary", "secondary", "ski", "site", "near", "auto"}:
            raise ValueError("styles requis : primary, secondary, ski, site, near, auto")
        return self


class DataSources(Model):
    dem_dir: Path
    fonts_dir: Path
    peaks_file: Path
    near_file: Path
    peaks_bbox: tuple[Number, Number, Number, Number]
    near_bbox: tuple[Number, Number, Number, Number]
    overpass_url: Annotated[str, Field(pattern=r"^https://[^\s]+$")] = "https://overpass-api.de/api/interpreter"
    geocoder_url: Annotated[str, Field(pattern=r"^https://[^\s]+$")] = "https://nominatim.openstreetmap.org/search"
    user_agent: Text

    @model_validator(mode="after")
    def check_boxes(self):
        for box in (self.peaks_bbox, self.near_bbox):
            south, west, north, east = box
            if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
                raise ValueError("bbox attendue : [sud, ouest, nord, est] en degres")
        return self


class Execution(Model):
    presets: Annotated[list[Text], Field(min_length=1)]
    themes: Annotated[list[Text], Field(min_length=1)]
    outdir: Path
    dpi: PositiveInt
    preview: StrictBool
    preview_dpi: PositiveInt
    no_grain: StrictBool
    cartouche: Literal["on", "off"] | None = None
    silhouette: Literal["on", "off"] | None = None
    visibility: Literal["silhouette", "layers"] | None = None
    mode: Literal["export", "preview"] = "export"
    preview_quality: Literal["faithful", "fast"] = "faithful"
    formats: Annotated[list[Literal["svg", "pdf", "png"]], Field(min_length=1)] = ["svg", "pdf", "png"]
    use_cache: StrictBool = True
    cache_dir: Path | None = None

    @model_validator(mode="after")
    def check_selections(self):
        if len(set(self.presets)) != len(self.presets) or len(set(self.themes)) != len(self.themes):
            raise ValueError("formats ou themes dupliques")
        if len(set(self.formats)) != len(self.formats):
            raise ValueError("formats d'export dupliques")
        return self


class StyleFiles(Model):
    render: Path
    typography: Path
    formats: dict[Text, Path]
    themes: dict[Text, Path]


class ProjectFile(Model):
    schema_version: Literal[1]
    observer: Observer
    data: DataSources
    landmarks: Path
    styles: StyleFiles
    poster: dict[str, object]
    execution: Execution


class Project(Model):
    schema_version: Literal[1] = 1
    kind: Literal["resolved"] = "resolved"
    observer: Observer
    data: DataSources
    landmarks: Landmarks
    poster: Poster
    formats: dict[Text, Format]
    themes: dict[Text, Theme]
    typography: Typography
    execution: Execution

    @model_validator(mode="after")
    def check_consistency(self):
        for values, pool in ((self.execution.presets, self.formats), (self.execution.themes, self.themes)):
            unknown = set(values) - set(pool)
            if unknown:
                raise ValueError(f"formats/themes inconnus : {', '.join(sorted(unknown))}")
        if self.poster.layer_edges_km[-1] * 1000 < self.observer.max_dist_m:
            raise ValueError("layer_edges_km ne couvre pas max_dist_m")
        for lo, hi in zip(self.poster.layer_edges_km, self.poster.layer_edges_km[1:]):
            step = self.observer.dist_step_m
            if (int(lo * 1000 / step) + 1) * step > min(hi * 1000, self.observer.max_dist_m):
                raise ValueError(f"strate {lo:g}-{hi:g} km sans echantillon : adapter dist_step_m ou les strates")
        return self

    def parameters(self, preset: str) -> dict:
        params = {**self.poster.model_dump(), **self.formats[preset].model_dump()}
        params.update(peaks_file=str(self.data.peaks_file), near_file=str(self.data.near_file))
        if self.execution.visibility is not None:
            params["visibility"] = self.execution.visibility
        return params


class UniqueLoader(yaml.SafeLoader):
    pass


def _unique_mapping(loader, node, deep=False):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if not isinstance(key, (str, int, float, bool)):
            raise ValueError("cle YAML non scalaire")
        if key in result:
            raise ValueError(f"cle YAML dupliquee : {key}")
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _unique_mapping)


def read_yaml(path: Path) -> dict:
    value = yaml.load(path.read_text(encoding="utf-8"), Loader=UniqueLoader)
    if not isinstance(value, dict):
        raise ValueError(f"{path} : un objet YAML est attendu")
    return value


def _resolve(base: Path, path: Path) -> Path:
    return (base / path).resolve()


def load_project(path: Path) -> Project:
    path = path.resolve()
    raw = read_yaml(path)
    if raw.get("kind") == "resolved":
        project = Project.model_validate(raw)
    else:
        spec = ProjectFile.model_validate(raw)
        base = path.parent
        poster = read_yaml(_resolve(base, spec.styles.render))
        poster.update(spec.poster)
        project = Project(
            observer=spec.observer, data=spec.data, execution=spec.execution,
            poster=Poster.model_validate(poster),
            landmarks=Landmarks.model_validate(read_yaml(_resolve(base, spec.landmarks))),
            typography=Typography.model_validate(read_yaml(_resolve(base, spec.styles.typography))),
            formats={k: Format.model_validate(read_yaml(_resolve(base, p))) for k, p in spec.styles.formats.items()},
            themes={k: Theme.model_validate(read_yaml(_resolve(base, p))) for k, p in spec.styles.themes.items()},
        )
    return resolve_paths(project, path.parent)


def resolve_paths(project: Project, base: Path) -> Project:
    data = project.data.model_dump()
    for key in ("dem_dir", "fonts_dir", "peaks_file", "near_file"):
        data[key] = _resolve(base, data[key])
    execution = project.execution.model_dump()
    execution["outdir"] = _resolve(base, execution["outdir"])
    if execution["cache_dir"] is not None:
        execution["cache_dir"] = _resolve(base, execution["cache_dir"])
    return Project.model_validate({
        **project.model_dump(), "data": data, "execution": execution,
    })
