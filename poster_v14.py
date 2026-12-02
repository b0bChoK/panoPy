# poster_v14.py — poster Pyrénées autonome : sommets via OSM, presets, thèmes jour/nuit, cartouche
# Dépend de : dem_local.py (MNT), peaks_osm.json (sommets), near_osm.json (églises / châteaux d'eau),
#             fonts/*.ttf (facultatif).
from __future__ import annotations

import argparse
import difflib
import json
import logging
import math
import re
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager
from matplotlib.collections import LineCollection
from matplotlib.colors import to_rgb
from matplotlib.lines import Line2D
from matplotlib.patches import Polygon, Rectangle
from scipy.interpolate import PchipInterpolator
from scipy.signal import find_peaks

from dem_local import fetch_elevations_local

logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)

# ==============================================================================
# 1. OBSERVATEUR ET CHAMP DE VUE
# ==============================================================================
OBS = dict(
    lat=43.31943, lon=1.53543,
    alt_m=264.0,                  # altitude "gonflée" de 10 m pour dégager la vue
    az_start=148.0, az_end=252.0,
    az_step=0.1,                  # grille fine (était 0.25) : les pointes lointaines ne passent plus entre les mailles
    max_dist_m=165_000.0,
    dist_step_m=250.0,            # (était 500)
    refraction_k=0.13, earth_radius_m=6_371_000.0,
    place_name="Cintegabelle",
    dpi=300,
)

# Massifs : (nom, az_min, az_max, "top" | "bottom")   — les deux derniers sont des estimations à ajuster
SECTORS = [
    ("PAYS DE SAULT", 150.0, 156.5, "top"),
    ("MASSIF DE TABE", 157.0, 164.0, "top"),
    ("VALLÉE DE L'ARIÈGE", 168.0, 175.0, "bottom"),
    ("ANDORRE", 176.5, 182.5, "top"),
    ("HAUT-COUSERANS", 188.0, 199.0, "top"),
    ("MASSIF DU VALIER", 206.0, 217.0, "top"),
    ("VAL D'ARAN", 218.5, 224.0, "top"),
    ("MASSIF DU POSETS", 228.5, 232.5, "top"),
    ("HAUTES-PYRÉNÉES", 238.0, 250.0, "top"),
]

# ==============================================================================
# 2. REPÈRES
# ==============================================================================
# Sommets : (nom affiché, niveau, altitude indicative ou None).
# Position et altitude viennent d'OSM (peaks_osm.json). L'altitude indicative départage les homonymes ;
# un candidat OSM dont l'altitude s'en écarte de plus de hint_tol_m est rejeté.
PEAKS = [
    ("Pic de Soularac", "primary", 2368),
    ("Mont Fourcat", "primary", 2001), ("Puig de la Grava", "primary", 2671),
    ("Mirabail", "primary", 2617), ("Pic de Mil Menut", "primary", 2778),
    ("Tosa de Siscaro", "primary", 2818), ("Pic de l'Estanyo", "primary", 2915),
    ("Pic de la Font Blanca", "primary", 2903), ("Pica d'Estats", "primary", 3143),
    ("Pic de Certascan", "primary", 2853), ("Mont-Roig", "primary", 2864),
    ("Tuc de Bonabe", "primary", 2720), ("Tuc de Barlonguera", "primary", 2802),
    ("Pic de Mauberme", "primary", 2881), ("Mont Valier", "primary", 2838),
    ("Aneto", "primary", 3404),
    ("Posets", "primary", 3375), ("Pic du Midi de Bigorre", "primary", 2877),
    ("Pic de Mariola", "secondary", None),
    ("Sarrat de Rouquieres", "secondary", 1630),
    ("La Frau", "secondary", 1925), ("Pic de l'Aspre", "secondary", 1011),
    ("Roc Negre", "secondary", 969), ("Rochers de la Mirouge", "secondary", 1542),
    ("Prat Moll", "secondary", 1999), ("Pic Oest de Casamanya", "secondary", 2746),
    ("Rocher de Batail", "secondary", 1715), ("Pic de Pioulou", "secondary", 2166),
    ("Cap de la Dosse", "secondary", 1948), ("Pic Près de Puntussan", "secondary", 2702),
    ("Pic de Seron", "secondary", 2489), ("Tuc de Marterat", "secondary", 2666),
    ("Pic del Port de Tavascan", "secondary", None), ("Pic du Portanech", "secondary", 2559),
    ("Pic de Bassibie", "secondary", 2543), ("Pic de Fonta", "secondary", 1934),
    ("Pic d'Echeil", "secondary", 875), ("Cap de Bouirech", "secondary", 1874),
    ("Cabaneres", "secondary", 753), ("Pic de Serre-Haute", "secondary", 2714),
    ("Pic de Serau", "secondary", 1720),
]

# Décalage manuel (en degrés d'azimut) appliqué à l'étiquette d'un sommet, ex. {"Posets": 0.2}.
# + = vers l'ouest (droite), - = vers l'est (gauche). À n'utiliser que si le diagnostic "↳" ne l'explique pas.
NUDGE_DEG: dict[str, float] = {}

# Repères à coordonnées fixes : (nom, lat, lon, altitude, niveau)
#   "ski" / "site" : posés sur la silhouette (pointillés si masqués) ; "place" : ville dans le bandeau du bas.
#   Les repères hors du champ de vue sont ignorés automatiquement (Tarbes, Lourdes : visibles si az_end ≥ ~268°).
#   Coordonnées des villes saisies de mémoire : vérifie azimut / distance dans la console.
FIXED = [
    ("Ax 3 Domaines", 42.7017, 1.8386, 1400, "ski"),
    ("Les Monts d'Olmes", 42.8317, 1.7433, 1450, "ski"),
    ("Guzet", 42.7850, 1.2980, 1500, "ski"),
    ("Château de Montségur", 42.8740, 1.8330, 1216, "site"),
    ("Foix", 42.9650, 1.6054, 400, "place"),
    ("Le Mas-d'Azil", 43.0786, 1.3617, 290, "place"),
    ("Saint-Girons", 42.9855, 1.1455, 400, "place"),
    ("Saint-Gaudens", 43.1086, 0.7236, 400, "place"),
    ("Lourdes", 43.0946, -0.0457, 420, "place"),
    ("Tarbes", 43.2328, 0.0781, 320, "place"),
]

# Repères proches (osm_id issus de near_osm.json, ou lat/lon).
#   h_m   : hauteur apparente ajoutée AU-DESSUS de la crête (0 = posé sur la crête). La hauteur OSM n'est pas utilisée.
#   ridge : True = repère ancré sur la crête dessinée de sa strate + crête mise en valeur (liseré discret).
NEAR_POIS = [
    dict(name="Église de Cintegabelle", osm_id="way/249545347", h_m=0.0),
    #dict(name="Église de Saint-Quirc", osm_id="way/369349171", h_m=0.0),
    dict(name="Église Saint-Julien", osm_id="way/249682648", h_m=0.0, ridge=True),
    dict(name="Château d'eau", osm_id="node/2562616713", h_m=0.0, ridge=True),
]

# ==============================================================================
# 3. PARAMÈTRES COMMUNS, PRESETS DE FORMAT, THÈMES
# ==============================================================================
POSTER = {
    "exaggeration": None,             # None = auto, plafonné par exaggeration_max du preset
    "valley_pad_deg": 0.3,            # marge sous la crête la plus basse : montre les strates proches
    # La strate 11,5–14 km isole la crête de Saint-Julien / du château d'eau (12,8 et 12,9 km).
    "layer_edges_km": [0, 6, 11.5, 14, 20, 30, 42, 55, 70, 85, 100, 118, 140, 165],
    "accent_layers_km": [(11.5, 14.0)],
    "accent_fade_deg": 5.0,
    "near_snap": True,                # ancre les POI "ridge" sur la crête dessinée de leur strate
    "smooth_deg": 0.18,               # lissage des crêtes, en degrés d'azimut (indépendant de az_step)
    "upsample": 3,
    "haze_length_km": 75.0, "mist_depth_cm": 1.8, "mist_strength": 0.55,
    "relief_depth_cm": 2.2, "relief_smooth": 2.0,
    "echo_n": 6, "echo_gap_cm": 0.16,

    "label_gap_cm": 0.18, "label_name_alt_gap_cm": 0.14, "label_pad_cm": 0.10,
    "show_secondary": True,
    "hidden_tol_deg": 0.12,
    "hidden_policy": "drop_secondary",   # "keep" | "drop_secondary" | "drop"
    # "silhouette" : masqué si plus bas que la silhouette globale (comportement v9–v13)
    # "layers"     : masqué seulement par une strate PLUS PROCHE ; trait posé sur la crête propre du sommet (expérimental)
    "visibility": "silhouette",
    "peak_snap_radius_m": 400,
    "hint_tol_m": 150,

    "peaks_file": "peaks_osm.json",
    "near_file": "near_osm.json",
    "cand_prominence_deg": 0.08, "fill_gap_deg": 1.6, "max_auto": 30,

    "compass_step_deg": 22.5, "compass_minor_deg": 5.0, "compass_show_degrees": False,

    # Pied de page : valeurs par défaut, surchargées par chaque thème (clés "cartouche", "footer_silhouette")
    "cartouche": True,
    "footer_silhouette": True,
    "title_rule": True,

    "serif": ["Cormorant Garamond", "EB Garamond", "Playfair Display", "Libre Baskerville", "Georgia", "DejaVu Serif"],
    "sans": ["Lato", "Source Sans 3", "Helvetica Neue", "Arial", "DejaVu Sans"],
    "title": "LES PYRÉNÉES",
    "data_credit": "Copernicus GLO-30",
    "output_base": "pyrenees_poster",
}

PRESETS = {
    "60x20": dict(
        poster_cm=(60.0, 20.0), margins_cm=dict(left=1.6, right=1.6, bottom=3.4, top=1.0),
        strip_cm=1.9, sector_headroom_cm=1.5, exaggeration_max=6.5, font_scale=1.0, fan_cm=1.4,
        title_size=21, title_y_cm=1.85, sub_y_cm=0.95, legend_y_cm=1.75, legend_width_cm=9.5,
        cartouche_cm=(30.0, 0.65, 2.0),            # (centre x, bas y, hauteur) en cm
        footer_sil_cm=(14.5, 1.0, 11.0, 0.9),      # (x, y, largeur, hauteur) en cm
    ),
    "60x30": dict(
        poster_cm=(60.0, 30.0), margins_cm=dict(left=2.0, right=2.0, bottom=4.8, top=1.6),
        strip_cm=2.4, sector_headroom_cm=2.0, exaggeration_max=8.0, font_scale=1.2, fan_cm=2.0,
        title_size=28, title_y_cm=2.7, sub_y_cm=1.3, legend_y_cm=2.6, legend_width_cm=11.0,
        cartouche_cm=(30.0, 0.9, 2.9),
        footer_sil_cm=(17.5, 1.4, 10.0, 1.2),
    ),
}

THEMES = {
    "day": dict(
        colors=dict(
            paper="#FBF9F5", frame="#17212B",
            sky_top="#E9EEF3", sky_mid="#F1F2F0", sky_horizon="#F8F0E5",
            glow="#F3C99C", haze="#DCE5EE", near="#25323F",
            rim="#FFFFFF", light="#FFF1DC", shade="#1B2733",
            ground="#3C4957", ground_bottom="#8795A3",
            ink="#17212B", ink2="#5E6B78", ski="#1E6B7B", site="#9A4B2F",
            sector="#1E6B7B", cream="#F3EFE6",
            accent="#A9755A", title="#17212B",
        ),
        relief_light=0.34, light_dir=1,
        glow_az=152.0, glow_width_deg=18.0, glow_strength=0.75, glow_height_cm=3.2,
        glow_smooth=0,                                            # en colonnes du ciel (480 sur tout le champ)
        accent_alpha=0.55, accent_lw=0.7, accent_halo=0.0,       # crête mise en valeur : discrète
        cartouche=True, footer_silhouette=True,
        stars=0, grain=True, grain_strength=0.05, grain_rgb=40,
    ),
    "night": dict(
        colors=dict(
            paper="#0C1520", frame="#8896A8",
            sky_top="#070D17", sky_mid="#122033", sky_horizon="#27405C",
            glow="#BE9A80",                      # dans colors (était #D9A070)
            haze="#2A3E58", near="#050A10",
            rim="#F0D9AE", light="#EBD3A8", shade="#010306",
            ground="#04080C", ground_bottom="#16222F",
            ink="#F0E8D6", ink2="#9FB1C4", ski="#80D3DB", site="#EBA574",
            sector="#E4C27C", cream="#E3DCCB",
            accent="#C7A584", title="#D9C7A0",
        ),
        relief_light=0.22, light_dir=-1, relief_smooth=3.5,
        glow_az=222.0, glow_width_deg=28.0, glow_strength=0.30, glow_height_cm=4.5,
        glow_smooth=8,                                            # ≈ 1,7° : adoucit les rayons verticaux
        accent_alpha=0.50, accent_lw=0.7, accent_halo=0.0,
        cartouche=False, footer_silhouette=False,
        stars=450, grain=True, grain_strength=0.045, grain_rgb=235,
    ),
}

STYLE = {
    "primary":   dict(fam="serif", size=8.2, weight="semibold", style="normal", color="ink",  alt_size=6.6, stem_lw=0.55),
    "secondary": dict(fam="serif", size=6.6, weight="normal",   style="italic", color="ink2", alt_size=5.6, stem_lw=0.40),
    "ski":       dict(fam="sans",  size=6.8, weight="semibold", style="normal", color="ski",  alt_size=5.8, stem_lw=0.50),
    "site":      dict(fam="serif", size=7.6, weight="semibold", style="italic", color="site", alt_size=6.2, stem_lw=0.50),
    "near":      dict(fam="serif", size=7.2, weight="semibold", style="italic", color="accent", alt_size=6.0, stem_lw=0.50),
}
STYLE["auto"] = STYLE["secondary"]
MARKERS = {"ski": "D", "site": "^", "near": "o"}

_STOP = {"pic", "pica", "tuc", "mont", "puig", "cap", "roc", "rocher", "rochers", "tosa", "sarrat",
         "de", "del", "dels", "la", "le", "les", "el", "l", "d", "du", "des", "ski"}

# ==============================================================================
# 4. OUTILS
# ==============================================================================
for _f in Path("fonts").glob("*.ttf"):
    font_manager.fontManager.addfont(str(_f))

def pick_font(candidates):
    names = {f.name for f in font_manager.fontManager.ttflist}
    return next((c for c in candidates if c in names), candidates[-1])

def save_fig(fig, path, retries=4, **kw):
    """savefig résistant aux verrous Windows (antivirus, aperçu, OneDrive) : réessaie, sinon nom horodaté."""
    path = Path(path)
    for attempt in range(1, retries + 1):
        try:
            fig.savefig(path, **kw)
            return path
        except OSError as exc:
            print(f"    ⚠ écriture de {path.name} impossible ({exc}) — tentative {attempt}/{retries}", flush=True)
            time.sleep(1.5 * attempt)
    alt = path.with_name(f"{path.stem}_{datetime.now():%H%M%S}{path.suffix}")
    fig.savefig(alt, **kw)
    print(f"    → enregistré sous {alt.name}", flush=True)
    return alt

def destination_point(lat_deg, lon_deg, bearing_deg, dist_m):
    r = OBS["earth_radius_m"]
    lat1, lon1, brng = map(math.radians, (lat_deg, lon_deg, bearing_deg))
    ad = dist_m / r
    lat2 = math.asin(math.sin(lat1) * math.cos(ad) + math.cos(lat1) * math.sin(ad) * math.cos(brng))
    lon2 = lon1 + math.atan2(math.sin(brng) * math.sin(ad) * math.cos(lat1),
                             math.cos(ad) - math.sin(lat1) * math.sin(lat2))
    return math.degrees(lat2), math.degrees(lon2)

def bearing_and_distance(lat2_deg, lon2_deg):
    """Azimut (°) et distance (m) de l'observateur vers (lat2, lon2)."""
    r = OBS["earth_radius_m"]
    lat1, lon1, lat2, lon2 = map(math.radians, (OBS["lat"], OBS["lon"], lat2_deg, lon2_deg))
    dlon = lon2 - lon1
    x = math.sin(dlon) * math.cos(lat2)
    y = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlon)
    az = (math.degrees(math.atan2(x, y)) + 360.0) % 360.0
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return az, 2.0 * r * math.asin(min(1.0, math.sqrt(a)))

def elevation_angle_deg(target_alt_m, dist_m):
    if dist_m <= 1.0:
        return 0.0
    drop = (1.0 - OBS["refraction_k"]) * dist_m**2 / (2.0 * OBS["earth_radius_m"])
    return math.degrees(math.atan2((target_alt_m - drop) - OBS["alt_m"], dist_m))

def lerp(c1, c2, t):
    a = np.array(to_rgb(c1) if isinstance(c1, str) else c1, dtype=float)
    b = np.array(to_rgb(c2) if isinstance(c2, str) else c2, dtype=float)
    return a * (1 - t) + b * t

def smooth(profile, sigma):
    if sigma <= 0:
        return profile
    r = int(3 * sigma) + 1
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    return np.convolve(np.pad(profile, r, mode="edge"), k, mode="valid")

def dms(v, pos, neg):
    h = pos if v >= 0 else neg
    v = abs(v)
    d = int(v)
    m = int((v - d) * 60)
    s = int(round(((v - d) * 60 - m) * 60))
    return f"{d}°{m:02d}’{s:02d}” {h}"          # ’ ” présents dans Lato (contrairement à ′ ″)

def spaced(text):
    return "   ".join(" ".join(w) for w in text.split(" "))

def fmt_alt(alt):
    return f"{int(round(alt)):,}".replace(",", "\u00a0") + "\u00a0m"

def fmt_km(d_m):
    return f"{d_m / 1000:.1f}".replace(".", ",") + "\u00a0km"

def compass_name(a):
    names = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSO", "SO", "OSO", "O", "ONO", "NO", "NNO"]
    return names[int(round(a / 22.5)) % 16]

def spread_positions(x, gaps):
    """Positions au plus près de x avec x[i+1]-x[i] >= gaps[i] (régression isotone)."""
    x = np.asarray(x, float)
    s = np.concatenate([[0.0], np.cumsum(gaps)])
    vals, wts = [], []
    for v in x - s:
        vals.append(v)
        wts.append(1)
        while len(vals) > 1 and vals[-2] > vals[-1]:
            v2, w2 = vals.pop(), wts.pop()
            v1, w1 = vals.pop(), wts.pop()
            vals.append((v1 * w1 + v2 * w2) / (w1 + w2))
            wts.append(w1 + w2)
    return np.repeat(vals, wts) + s

# ---- correspondance de noms (FR / ES / CA / OC) ----
def _tokens(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.findall(r"[a-z0-9]+", s)

def _key(s):
    t = [w for w in _tokens(s) if w not in _STOP]
    return " ".join(t or _tokens(s))

def _same_key(ka, kb):
    sa, sb = set(ka.split()), set(kb.split())
    if ka == kb or (sa and sb and (sa <= sb or sb <= sa)):
        return True
    return abs(len(ka) - len(kb)) <= 3 and ka[:2] == kb[:2] \
        and difflib.SequenceMatcher(None, ka, kb).ratio() >= 0.85

# ---- lecture OSM ----
def load_osm(path):
    p = Path(path)
    if not p.exists():
        return []
    out = []
    for el in json.loads(p.read_text(encoding="utf-8")).get("elements", []):
        lat = el.get("lat", el.get("center", {}).get("lat"))
        lon = el.get("lon", el.get("center", {}).get("lon"))
        if lat is None or lon is None:
            continue
        out.append(dict(key=f"{el['type']}/{el['id']}", lat=lat, lon=lon, tags=el.get("tags", {})))
    return out

def parse_num(v):
    try:
        return float(str(v).replace(",", ".").split()[0])
    except (ValueError, IndexError):
        return float("nan")

def load_peaks(path):
    out = []
    for p in load_osm(path):
        if "name" in p["tags"]:
            p["name"] = p["tags"]["name"]
            p["ele"] = parse_num(p["tags"].get("ele", ""))
            p["nkey"] = _key(p["name"])
            out.append(p)
    return out

def refine_summit(lat0, lon0, alt, radius_m):
    """Point du MNT proche de (lat0, lon0) dont l'altitude colle à alt (alt=None : le plus haut)."""
    step = 30.0
    off = np.arange(-radius_m, radius_m + step, step)
    dy, dx = np.meshgrid(off, off, indexing="ij")
    dist = np.hypot(dx, dy)
    m = dist <= radius_m
    dy, dx, dist = dy[m], dx[m], dist[m]
    lat = lat0 + dy / 111_320.0
    lon = lon0 + dx / (111_320.0 * math.cos(math.radians(lat0)))
    elev = np.asarray(fetch_elevations_local(list(zip(lat.tolist(), lon.tolist()))), dtype=float)
    score = (np.abs(elev - alt) if alt is not None else -elev) + 0.02 * dist
    j = int(np.argmin(score))
    return float(lat[j]), float(lon[j]), float(elev[j]), float(dist[j])

def compute_angle_matrix():
    az0, az1, step = OBS["az_start"], OBS["az_end"], OBS["az_step"]
    azs = np.arange(az0, az1 + step / 2, step)
    ds = np.arange(OBS["dist_step_m"], OBS["max_dist_m"] + OBS["dist_step_m"] / 2, OBS["dist_step_m"])
    print(f"Grille : {len(azs)} azimuts × {len(ds)} distances = {len(azs) * len(ds):,} points MNT".replace(",", " "))
    pts = [destination_point(OBS["lat"], OBS["lon"], float(a), float(d)) for a in azs for d in ds]
    elev = np.array(fetch_elevations_local(pts), dtype=float).reshape(len(azs), len(ds))
    drop = (1.0 - OBS["refraction_k"]) * ds**2 / (2.0 * OBS["earth_radius_m"])
    ang = np.degrees(np.arctan2(elev - drop[None, :] - OBS["alt_m"], ds[None, :]))
    return azs, ds, ang, elev

def crest_candidates(P, azs, ds, ang, elev, az_f, sil):
    pk, _ = find_peaks(sil, prominence=P["cand_prominence_deg"])
    out = []
    for j in pk:
        az = float(az_f[j])
        i = int(np.argmin(np.abs(azs - az)))
        k = int(np.argmax(ang[i]))
        lat, lon = destination_point(OBS["lat"], OBS["lon"], float(azs[i]), float(ds[k]))
        out.append(dict(az=az, dist=float(ds[k]), lat=lat, lon=lon, alt=float(elev[i, k])))
    return out

def add_grain(fig, strength, rgb, ppi=150, seed=7):
    w_in, h_in = fig.get_size_inches()
    nx, ny = int(w_in * ppi), int(h_in * ppi)
    a = np.clip(np.random.default_rng(seed).normal(strength * 0.6, strength * 0.5, (ny, nx)), 0, 0.12)
    rgba = np.zeros((ny, nx, 4), np.uint8)
    rgba[..., :3] = rgb
    rgba[..., 3] = (a * 255).astype(np.uint8)
    g = fig.add_axes([0, 0, 1, 1], zorder=100)
    g.axis("off")
    g.imshow(rgba, aspect="auto", interpolation="bilinear")

@dataclass
class Entry:
    name: str
    sub: str | None          # texte secondaire : altitude ("2 784 m") ou distance ("12,8 km")
    kind: str
    az: float
    anchor: float
    dist_m: float = 0.0
    name_w: float = 0.0
    alt_w: float = 0.0
    line_h: float = 0.0
    len_cm: float = 0.0
    hidden: bool = False

# ==============================================================================
# 5. MODE --discover : lister églises et châteaux d'eau proches
# ==============================================================================
def discover(P):
    near = load_osm(P["near_file"])
    if not near:
        raise SystemExit(f"{P['near_file']} introuvable ou vide : lance d'abord get_near.ps1")
    az0, az1 = OBS["az_start"], OBS["az_end"]
    rows = []
    for e in near:
        t = e["tags"]
        is_water = t.get("man_made") in ("water_tower", "storage_tank") or "water" in t.get("tower:type", "")
        is_church = t.get("building") in ("church", "chapel") or t.get("amenity") == "place_of_worship"
        if not (is_water or is_church):
            continue
        az, d = bearing_and_distance(e["lat"], e["lon"])
        if az0 <= az <= az1 and d <= 15_000:
            rows.append((az, d, e, "château d'eau" if is_water else "église/chapelle"))
    if not rows:
        print("Rien trouvé dans le champ de vue (< 15 km).")
        return
    grounds = fetch_elevations_local([(e["lat"], e["lon"]) for _, _, e, _ in rows])
    print(f"{'osm_id':16s} {'type':16s} {'nom':36s} {'az':>7s} {'dist':>7s} {'sol':>6s} {'angle (sol)':>11s}")
    for (az, d, e, kind), g in sorted(zip(rows, grounds), key=lambda x: x[0][0]):
        print(f"{e['key']:16s} {kind:16s} {e['tags'].get('name', '(sans nom)')[:36]:36s} "
              f"{az:6.1f}° {d / 1000:5.1f}km {g:5.0f}m {elevation_angle_deg(g, d):10.2f}°")
    print("\nCopie l'osm_id voulu dans NEAR_POIS (osm_id=\"way/123456\").")

# ==============================================================================
# 6. PRÉPARATION DES DONNÉES (indépendante du thème)
# ==============================================================================
def prepare(P):
    serif, sans = pick_font(P["serif"]), pick_font(P["sans"])
    fam = {"serif": serif, "sans": sans}
    fs = P["font_scale"]
    print(f"Polices : serif={serif}, sans={sans}")
    plt.rcParams["svg.fonttype"] = "path"
    plt.rcParams["pdf.fonttype"] = 42

    az0, az1 = OBS["az_start"], OBS["az_end"]
    azs, ds, ang, elev = compute_angle_matrix()
    az_f = np.linspace(az0, az1, (len(azs) - 1) * P["upsample"] + 1)
    sigma = P["smooth_deg"] / OBS["az_step"]          # lissage exprimé en échantillons d'azimut

    edges = np.array(P["layer_edges_km"], dtype=float) * 1000.0
    layers, reps, spans = [], [], []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (ds > lo) & (ds <= hi)
        if m.any():
            prof = smooth(ang[:, m].max(axis=1), sigma)
            layers.append(PchipInterpolator(azs, prof)(az_f))
            reps.append(0.5 * (lo + hi))
            spans.append((lo / 1000.0, hi / 1000.0))
    sil = np.max(layers, axis=0)
    y_min = float(sil.min()) - P["valley_pad_deg"]
    print(f"Silhouette : min {sil.min():+.2f}° · max {sil.max():+.2f}° · bas du cadre {y_min:+.2f}°")

    def layer_index(dist_m):
        d = dist_m / 1000.0
        return next((i for i, (lo, hi) in enumerate(spans) if lo < d <= hi), None)

    def anchor_at(az, dist_m):
        """Ordonnée où se termine le trait d'un repère : silhouette globale, ou crête propre de sa strate."""
        if P["visibility"] == "layers":
            i = layer_index(dist_m)
            if i is not None:
                return float(np.interp(az, az_f, layers[i]))
        return float(np.interp(az, az_f, sil))

    def is_hidden(alt, dist, az):
        a = elevation_angle_deg(alt, dist)
        if P["visibility"] == "layers":
            d = dist / 1000.0
            nearer = [float(np.interp(az, az_f, layers[i])) for i, (lo, hi) in enumerate(spans) if hi <= d]
            ref = max(nearer) if nearer else -99.0
        else:
            ref = float(np.interp(az, az_f, sil))
        return a < ref - P["hidden_tol_deg"]

    def drop_hidden(hidden, tier):
        pol = P["hidden_policy"]
        return hidden and (pol == "drop" or (pol == "drop_secondary" and tier in ("secondary", "auto")))

    W, H = P["poster_cm"]
    mfig = plt.figure(figsize=(W / 2.54, H / 2.54), dpi=OBS["dpi"])
    renderer = mfig.canvas.get_renderer()

    def text_w(s, family, size, weight="normal", style="normal"):
        t = mfig.text(0, 0, s, fontfamily=family, fontsize=size, fontweight=weight, fontstyle=style)
        w = t.get_window_extent(renderer).width
        t.remove()
        return w / mfig.dpi * 2.54

    def new_entry(name, tier, az, anchor, sub=None, hidden=False, dist=0.0):
        st = STYLE[tier]
        label = f"Ski · {name}" if tier == "ski" else name
        e = Entry(label, sub, tier, az, anchor, dist_m=dist, hidden=hidden)
        e.name_w = text_w(label, fam[st["fam"]], st["size"] * fs, st["weight"], st["style"])
        e.alt_w = text_w(sub, sans, st["alt_size"] * fs) if sub else 0.0
        e.line_h = st["size"] * fs * 1.25 / 72 * 2.54
        e.len_cm = e.name_w + (P["label_name_alt_gap_cm"] + e.alt_w if e.alt_w else 0.0)
        return e

    peaks_osm = load_peaks(P["peaks_file"])
    print(f"OSM : {len(peaks_osm)} sommets nommés dans {P['peaks_file']}")
    used_keys: set[str] = set()
    entries: list[Entry] = []
    places: list[tuple[float, str, float]] = []

    # --- 1. sommets : résolus par nom dans OSM ---
    for name, tier, hint in PEAKS:
        if tier == "secondary" and not P["show_secondary"]:
            continue
        kn = _key(name)
        cands = []
        for p in peaks_osm:
            if not _same_key(kn, p["nkey"]):
                continue
            az, d = bearing_and_distance(p["lat"], p["lon"])
            if az0 - 1.0 <= az <= az1 + 1.0 and d <= OBS["max_dist_m"]:
                cands.append((p, az, d))
        if not cands:
            print(f"    {name:26s} ✗ introuvable dans OSM (dans le champ de vue)")
            continue
        if hint is not None:   # rejette les candidats dont l'altitude connue est incohérente
            ok = [c for c in cands if math.isnan(c[0]["ele"]) or abs(c[0]["ele"] - hint) <= P["hint_tol_m"]]
            if not ok:
                print(f"    {name:26s} ✗ {len(cands)} candidat(s) OSM, tous à plus de {P['hint_tol_m']} m "
                      f"de l'altitude indicative {hint} m")
                continue
            cands = ok

        def score(c):
            p = c[0]
            e = p["ele"]
            s = 200.0 * (1.0 - difflib.SequenceMatcher(None, kn, p["nkey"]).ratio())   # nom proche
            if hint is not None:
                s += abs(e - hint) if not math.isnan(e) else 100.0                    # sans altitude : pénalisé
            else:
                s -= 0.0 if math.isnan(e) else e                                        # sans indice : le plus haut
            return s

        cands.sort(key=score)
        best, _, _ = cands[0]
        if best["key"] in used_keys:
            print(f"    {name:26s} ✗ déjà utilisé par un autre repère ({best['name']})")
            continue
        if len(cands) > 1:
            print(f"    {name:26s} ? {len(cands)} candidats ; retenu : {best['key']} (ele {best['ele']})")
        la, lo, el, shift = refine_summit(best["lat"], best["lon"], None, P["peak_snap_radius_m"])
        az, dist = bearing_and_distance(la, lo)
        if not (az0 <= az <= az1):
            continue
        nudge = NUDGE_DEG.get(name, 0.0)
        az_use = az + nudge
        alt_label = best["ele"] if not math.isnan(best["ele"]) else el
        note = f"  ⚠ OSM {alt_label:.0f} m vs indicatif {hint}" if hint and abs(alt_label - hint) > 100 else ""
        hidden = is_hidden(el, dist, az)
        print(f"    {name:26s} az={az:7.2f}° d={dist / 1000:5.1f} km  OSM «{best['name']}» {best['key']} "
              f"ele={alt_label:.0f} ; calé de {shift:3.0f} m (MNT {el:.0f}){note}"
              f"{f'  [décalé de {nudge:+.2f}°]' if nudge else ''}{'  [masqué]' if hidden else ''}")
        if tier == "primary":   # diagnostic : le sommet attendu est-il bien dans la silhouette dessinée ?
            a_exp = elevation_angle_deg(el, dist)
            s_here = float(np.interp(az_use, az_f, sil))
            w = np.abs(az_f - az_use) <= 0.6
            j = int(np.argmax(sil[w]))
            az_pk, s_pk = float(az_f[w][j]), float(sil[w][j])
            warn = "  ⚠ silhouette plus basse que le sommet attendu" if (s_here < a_exp - 0.10 and not hidden) else ""
            print(f"      ↳ attendu {a_exp:+.2f}° · silhouette ici {s_here:+.2f}° · "
                  f"crête voisine la plus haute {s_pk:+.2f}° à {az_pk - az_use:+.2f}°{warn}")
        if drop_hidden(hidden, tier):
            continue
        used_keys.add(best["key"])
        entries.append(new_entry(name, tier, az_use, anchor_at(az_use, dist), fmt_alt(alt_label), hidden, dist))

    # --- 2. repères fixes (stations, site, villes) ---
    for name, lat, lon, alt, tier in FIXED:
        az, dist = bearing_and_distance(lat, lon)
        if not (az0 <= az <= az1):
            print(f"    {name:26s} hors du champ de vue (az={az:6.1f}°, d={dist / 1000:5.1f} km)")
            continue
        if tier == "place":
            label = f"{name}  ·  {fmt_km(dist)}"
            print(f"    {name:26s} az={az:7.2f}° d={dist / 1000:5.1f} km  → bandeau du bas")
            places.append((az, label, text_w(label, sans, 6.8 * fs)))
            continue
        hidden = is_hidden(alt, dist, az)
        print(f"    {name:26s} az={az:7.2f}° d={dist / 1000:5.1f} km{'  [masqué : pointillés]' if hidden else ''}")
        entries.append(new_entry(name, tier, az, anchor_at(az, dist),
                                 None if tier == "ski" else fmt_alt(alt), hidden, dist))

    # --- 3. repères proches (églises, château d'eau) ---
    near_osm = {e["key"]: e for e in load_osm(P["near_file"])}
    ridge_az: list[float] = []
    for poi in NEAR_POIS:
        h = float(poi.get("h_m", 0.0))
        if poi.get("lat") is not None:
            lat, lon, osm_h = poi["lat"], poi["lon"], float("nan")
        elif poi.get("osm_id") in near_osm:
            e = near_osm[poi["osm_id"]]
            lat, lon, osm_h = e["lat"], e["lon"], parse_num(e["tags"].get("height", ""))
        else:
            print(f"    {poi['name']:26s} ✗ ignoré : osm_id absent de {P['near_file']} (voir --discover)")
            continue
        az, dist = bearing_and_distance(lat, lon)
        ground = float(fetch_elevations_local([(lat, lon)])[0])
        a_true = elevation_angle_deg(ground + h, dist)
        anchor, note = a_true, ""
        idx = layer_index(dist)
        if poi.get("ridge") and P["near_snap"] and idx is not None:
            crest = float(np.interp(az, az_f, layers[idx]))
            anchor = crest + math.degrees(math.atan2(h, dist))
            note = (f" | crête strate {spans[idx][0]:g}–{spans[idx][1]:g} km = {crest:+.2f}° "
                    f"(sol+h seul : {a_true:+.2f}°)")
        in_frame = (az0 <= az <= az1) and anchor >= y_min + 0.05
        hn = f" | hauteur OSM {osm_h:.0f} m ignorée" if not math.isnan(osm_h) else ""
        print(f"    {poi['name']:26s} az={az:7.2f}° d={dist / 1000:5.2f} km sol={ground:.0f} m h={h:.0f} m "
              f"repère={anchor:+.2f}° {'→ cadre' if in_frame else '→ bandeau du bas'}{note}{hn}")
        if not (az0 <= az <= az1):
            continue
        if poi.get("ridge"):
            ridge_az.append(az)
            if not any(a0 < dist / 1000 <= a1 for a0, a1 in P["accent_layers_km"]):
                print(f"      ⚠ {dist / 1000:.1f} km hors des strates accent {P['accent_layers_km']} : "
                      f"ajuste accent_layers_km / layer_edges_km")
        if in_frame:
            entries.append(new_entry(poi["name"], "near", az, anchor, fmt_km(dist), False, dist))
        else:
            label = f"{poi['name']}  ·  {fmt_km(dist)}"
            places.append((az, label, text_w(label, sans, 6.8 * fs)))
    accent_az = (min(ridge_az) - 1.5, max(ridge_az) + 1.5) if ridge_az else None

    # --- 4. comblement des trous par des crêtes visibles nommées dans OSM ---
    print(f"Crêtes candidates (trous > {P['fill_gap_deg']}°)")
    taken = [e.az for e in entries]
    taken_u: list[float] = []
    unnamed = []
    n_auto = 0
    for c in sorted(crest_candidates(P, azs, ds, ang, elev, az_f, sil), key=lambda c: -c["alt"]):
        if n_auto >= P["max_auto"]:
            break
        if min((abs(c["az"] - a) for a in taken), default=999.0) < P["fill_gap_deg"]:
            continue
        la, lo, el, _ = refine_summit(c["lat"], c["lon"], None, 800.0)
        k, cs = 111_320.0, math.cos(math.radians(la))
        best, best_sc = None, 1e9
        for p in peaks_osm:
            dd = math.hypot((p["lat"] - la) * k, (p["lon"] - lo) * k * cs)
            if dd > 1200.0 or p["key"] in used_keys:
                continue
            if not math.isnan(p["ele"]) and abs(p["ele"] - el) > 80:
                continue
            sc = dd + (0.0 if math.isnan(p["ele"]) else abs(p["ele"] - el))
            if sc < best_sc:
                best, best_sc = p, sc
        if best:
            az, dist = bearing_and_distance(la, lo)
            if not (az0 <= az <= az1):
                continue
            alt_label = best["ele"] if not math.isnan(best["ele"]) else el
            hidden = is_hidden(el, dist, az)
            print(f"    auto : {best['name']:26s} az={az:7.2f}° d={dist / 1000:5.1f} km ele={alt_label:.0f}")
            if drop_hidden(hidden, "auto"):
                continue
            used_keys.add(best["key"])
            entries.append(new_entry(best["name"], "auto", az, anchor_at(az, dist), fmt_alt(alt_label), hidden, dist))
            taken.append(az)
            n_auto += 1
        elif min((abs(c["az"] - a) for a in taken_u), default=999.0) >= P["fill_gap_deg"]:
            taken_u.append(c["az"])
            unnamed.append((c["az"], c["dist"] / 1000.0, el))
    for az, dk, el in sorted(unnamed)[:20]:
        print(f"    crête sans nom OSM : az={az:7.2f}°  d={dk:5.1f} km  alt≈{el:.0f} m")
    entries.sort(key=lambda e: e.az)
    print(f"{len(entries)} étiquettes ({n_auto} automatiques)")
    plt.close(mfig)

    return dict(serif=serif, sans=sans, az_f=az_f, sil=sil, y_min=y_min, layers=layers, reps=reps,
                spans=spans, entries=entries, places=places, accent_az=accent_az)

# ==============================================================================
# 7. CARTOUCHE DE SITUATION
# ==============================================================================
def draw_cartouche(fig, P, C, entries, fs, W, H):
    cx, y0, hc = P["cartouche_cm"]
    az0, az1 = OBS["az_start"], OBS["az_end"]
    R, m = OBS["max_dist_m"] / 1000.0, 14.0
    ang = np.radians(np.linspace(az0, az1, 160))
    ax_, ay_ = R * np.sin(ang), R * np.cos(ang)                    # nord en haut, est à droite
    xmin, xmax = min(ax_.min(), 0.0), max(ax_.max(), 0.0)
    ymin, ymax = min(ay_.min(), 0.0), max(ay_.max(), 0.0)
    k = hc / (ymax - ymin + 2 * m)                                  # cm par km
    wc = (xmax - xmin + 2 * m) * k
    cax = fig.add_axes([(cx - wc / 2) / W, y0 / H, wc / W, hc / H])
    cax.set_xlim(xmin - m, xmax + m)
    cax.set_ylim(ymin - m, ymax + m)
    cax.axis("off")
    cax.add_patch(Polygon(np.column_stack([np.r_[0, ax_], np.r_[0, ay_]]), closed=True,
                          fc=C["ink2"], ec="none", alpha=0.10))
    cax.plot(np.r_[0, ax_, 0], np.r_[0, ay_, 0], color=C["ink2"], lw=0.4, alpha=0.9)
    for r in (50, 100, 150):
        cax.plot(r * np.sin(ang), r * np.cos(ang), color=C["ink2"], lw=0.25, alpha=0.45, ls=(0, (2, 2)))
        cax.text(4, -r, f"{r}" + (" km" if r == 150 else ""), fontsize=4.2 * fs, color=C["ink2"],
                 ha="left", va="center")
    prim = [e for e in entries if e.kind == "primary" and e.dist_m > 0]
    cax.scatter([e.dist_m / 1000 * math.sin(math.radians(e.az)) for e in prim],
                [e.dist_m / 1000 * math.cos(math.radians(e.az)) for e in prim],
                s=2.4 * fs, color=C["ink"], linewidths=0, zorder=5)
    cax.plot(0, 0, "o", ms=3.0 * fs, color=C["accent"], zorder=6)
    nx_ = xmin + 8
    cax.plot([nx_, nx_], [ymax - 30, ymax - 4], color=C["ink2"], lw=0.4)
    cax.text(nx_, ymax - 1, "N", ha="center", va="bottom", fontsize=4.8 * fs, color=C["ink2"])

# ==============================================================================
# 8. RENDU D'UN THÈME
# ==============================================================================
def render(D, P, preset, theme, args):
    T = THEMES[theme]
    C = T["colors"]
    serif, sans = D["serif"], D["sans"]
    fam = {"serif": serif, "sans": sans}
    fs = P["font_scale"]
    az_f, sil, layers, reps, spans = D["az_f"], D["sil"], D["layers"], D["reps"], D["spans"]
    entries, places, accent_az = D["entries"], D["places"], D["accent_az"]
    az0, az1 = OBS["az_start"], OBS["az_end"]

    def flag(key, cli):      # le thème décide ; la ligne de commande peut forcer on / off
        return (cli == "on") if cli else bool(T.get(key, P.get(key, False)))

    show_cart = flag("cartouche", args.cartouche)
    show_sil = flag("footer_silhouette", args.silhouette)
    print(f"\n=== {preset} · thème « {theme} » · cartouche {'oui' if show_cart else 'non'} · "
          f"silhouette {'oui' if show_sil else 'non'} ===")

    W, H = P["poster_cm"]
    mg = P["margins_cm"]
    ax_w, ax_h = W - mg["left"] - mg["right"], H - mg["bottom"] - mg["top"]
    xcm = ax_w / (az1 - az0)
    fig = plt.figure(figsize=(W / 2.54, H / 2.54), dpi=OBS["dpi"], facecolor=C["paper"])
    ax = fig.add_axes([mg["left"] / W, mg["bottom"] / H, ax_w / W, ax_h / H])
    ax.set_facecolor(C["paper"])

    # --- exagération verticale ---
    y_min = D["y_min"]
    sector_cm, strip_cm, gap, fan = P["sector_headroom_cm"], P["strip_cm"], P["label_gap_cm"], P["fan_cm"]
    max_len = max((e.len_cm for e in entries), default=0.0)
    if P["exaggeration"] is None:
        h_deg = float(sil.max()) - y_min
        room = ax_h - sector_cm - strip_cm - gap - fan - max_len
        E = min(P["exaggeration_max"], 0.97 * room / (h_deg * xcm))
    else:
        E = P["exaggeration"]
    s = xcm * E
    y_bot = y_min - strip_cm / s
    y_top = y_bot + ax_h / s
    to_cm = lambda y: (y - y_bot) * s
    to_y = lambda c: y_bot + c / s
    print(f"Exagération verticale : ×{E:.2f}")

    # --- ciel : dégradé + lueur calés sur la crête locale ---
    nx_s, ny_s = 480, 256
    xs_s = np.linspace(az0, az1, nx_s)
    ys_s = np.linspace(y_top, y_bot, ny_s)
    y_ref = float(np.median(sil))
    u = np.clip((y_top - ys_s) / max(y_top - y_ref, 1e-6), 0, 1)[:, None, None]
    a_ = np.clip(u / 0.5, 0, 1)
    b_ = np.clip((u - 0.5) / 0.5, 0, 1) ** 1.5
    base = lerp(lerp(C["sky_top"], C["sky_mid"], a_), C["sky_horizon"], b_)
    crest_x = np.interp(xs_s, az_f, sil)
    if T.get("glow_smooth", 0) > 0:
        crest_x = smooth(crest_x, T["glow_smooth"])       # adoucit les rayons verticaux du ciel
    d_cm = np.clip((ys_s[:, None] - crest_x[None, :]) * s, 0, None)
    gx = np.exp(-0.5 * ((xs_s - T["glow_az"]) / T["glow_width_deg"]) ** 2)[None, :]
    g = (T["glow_strength"] * gx * np.exp(-d_cm / T["glow_height_cm"]))[..., None]
    sky = base * (1 - g) + np.array(to_rgb(C["glow"])) * g
    ax.imshow(sky, extent=(az0, az1, y_bot, y_top), aspect="auto", origin="upper", zorder=0)

    if T["stars"]:
        rng = np.random.default_rng(11)
        n = T["stars"]
        sx = rng.uniform(az0, az1, n)
        sy = to_y(rng.uniform(0, ax_h, n))
        above_cm = (sy - np.interp(sx, az_f, sil)) * s
        keep = above_cm > 0.3
        alpha = rng.uniform(0.25, 0.9, n) * np.clip(above_cm / 3.0, 0, 1)
        cols = np.column_stack([np.tile(to_rgb(C["cream"]), (n, 1)), alpha])
        ax.scatter(sx[keep], sy[keep], s=rng.uniform(0.15, 1.5, n)[keep] * fs, c=cols[keep],
                   linewidths=0, zorder=1)

    # --- strates, du lointain au proche ---
    L = P["haze_length_km"] * 1000.0
    layer_tfar = lambda rep: 1.0 - math.exp(-rep / L)
    layer_col = lambda rep: lerp(C["near"], C["haze"], layer_tfar(rep) ** 0.9)
    is_acc = lambda sp: any(sp[0] >= a0 - 1e-6 and sp[1] <= a1 + 1e-6 for a0, a1 in P["accent_layers_km"])
    nx, ny = 400, 64
    xs_img = np.linspace(az0, az1, nx)
    ys_img = np.linspace(y_top, y_bot, ny)
    light_rgb, shade_rgb = np.array(to_rgb(C["light"])), np.array(to_rgb(C["shade"]))
    haze_rgb = np.array(to_rgb(C["haze"]))
    rs = T.get("relief_smooth", P["relief_smooth"])
    for rank, idx in enumerate(reversed(range(len(layers)))):
        crest = layers[idx]
        tfar = layer_tfar(reps[idx])
        col = layer_col(reps[idx])
        z = 10 + rank * 2
        c_img = np.interp(xs_img, az_f, crest)
        depth_cm = (c_img[None, :] - ys_img[:, None]) * s
        k = np.clip(depth_cm / P["mist_depth_cm"], 0, 1) ** 1.3 * P["mist_strength"] * (0.35 + 0.65 * tfar)
        img = col[None, None, :] * (1 - k[..., None]) + haze_rgb[None, None, :] * k[..., None]
        slope = np.gradient(smooth(c_img, rs), xs_img[1] - xs_img[0])
        lit = np.clip(slope * E / 1.5, -1.0, 1.0) * T["light_dir"]
        amt = (T["relief_light"] * (1 - 0.6 * tfar) * np.abs(lit)[None, :]
               * np.exp(-np.clip(depth_cm, 0, None) / P["relief_depth_cm"]))
        tgt = np.where(lit[None, :, None] > 0, light_rgb, shade_rgb)
        img = img * (1 - amt[..., None]) + tgt * amt[..., None]
        im = ax.imshow(img, extent=(az0, az1, y_bot, y_top), aspect="auto", origin="upper",
                       interpolation="bilinear", zorder=z)
        poly = Polygon(np.column_stack([np.r_[az_f, az_f[-1], az_f[0]], np.r_[crest, y_bot - 5, y_bot - 5]]),
                       closed=True, transform=ax.transData)
        im.set_clip_path(poly)
        ax.plot(az_f, crest, color=lerp(col, C["rim"], 0.35), lw=0.45 + 0.35 * (1 - tfar),
                alpha=0.8, zorder=z + 1, solid_capstyle="round")
        if tfar < 0.55:
            for j in range(1, P["echo_n"] + 1):
                ax.plot(az_f, crest - j * P["echo_gap_cm"] / s, color=lerp(col, C["ink"], 0.25), lw=0.3,
                        alpha=0.45 * (1 - j / (P["echo_n"] + 1)), zorder=z + 0.5)
        # crête mise en valeur : ligne fine et discrète, estompée de part et d'autre (halo optionnel)
        if accent_az and is_acc(spans[idx]):
            lo_a, hi_a = accent_az
            dist_az = np.maximum.reduce([lo_a - az_f, az_f - hi_a, np.zeros_like(az_f)])
            wgt = np.clip(1.0 - dist_az / P["accent_fade_deg"], 0.0, 1.0)
            pts = np.column_stack([az_f, crest])
            segs = np.stack([pts[:-1], pts[1:]], axis=1)
            wm = 0.5 * (wgt[:-1] + wgt[1:])
            rgb = to_rgb(C["accent"])
            for lw_, a_max in ((T["accent_lw"] * 3.0, T["accent_halo"]), (T["accent_lw"], T["accent_alpha"])):
                if a_max <= 0:
                    continue
                cols = np.column_stack([np.tile(rgb, (len(wm), 1)), a_max * wm])
                ax.add_collection(LineCollection(segs, colors=cols, linewidths=lw_, zorder=z + 1.3))

    # --- bandeau du bas ---
    strip_top = to_y(strip_cm)
    grad = lerp(C["ground"], C["ground_bottom"], np.linspace(0, 1, 64)[:, None, None])
    ax.imshow(grad, extent=(az0, az1, y_bot, strip_top), aspect="auto", origin="upper", zorder=50)
    ax.plot([az0, az1], [strip_top] * 2, color=C["cream"], lw=0.4, alpha=0.35, zorder=51)

    # --- étiquettes en éventail ---
    if entries:
        ceiling = ax_h - sector_cm
        y_b = max(ceiling - max_len, to_cm(float(sil.max())) + gap + fan)
        y_e = y_b - fan
        if y_b + max_len > ceiling + 1e-6:
            print("    ⚠ étiquettes plus hautes que prévu : réduis fan_cm ou exaggeration_max")
        x_a = np.array([(e.az - az0) * xcm for e in entries])
        gaps = [(entries[i].line_h + entries[i + 1].line_h) / 2 + P["label_pad_cm"] for i in range(len(entries) - 1)]
        x_l = spread_positions(x_a, gaps) if gaps else x_a.copy()
        lo_b, hi_b = entries[0].line_h / 2 + 0.15, ax_w - entries[-1].line_h / 2 - 0.15
        x_l[0] = max(x_l[0], lo_b)
        for i in range(1, len(x_l)):
            x_l[i] = max(x_l[i], x_l[i - 1] + gaps[i - 1])
        x_l[-1] = min(x_l[-1], hi_b)
        for i in range(len(x_l) - 2, -1, -1):
            x_l[i] = min(x_l[i], x_l[i + 1] - gaps[i])

        for e, xl in zip(entries, x_l):
            st = STYLE[e.kind]
            color = C[st["color"]]
            xl_deg = az0 + xl / xcm
            ls = (0, (1.5, 2.0)) if e.hidden else "-"
            ax.plot([e.az, e.az, xl_deg], [e.anchor, to_y(y_e), to_y(y_b - 0.05)], color=color, ls=ls,
                    lw=st["stem_lw"], alpha=0.85, zorder=60, solid_capstyle="butt", solid_joinstyle="round")
            if e.kind in MARKERS:
                ax.plot(e.az, e.anchor, marker=MARKERS[e.kind], ms=2.8 * fs, color=color,
                        markerfacecolor="none" if e.hidden else color, markeredgecolor=color,
                        markeredgewidth=0.5, zorder=61)
            ax.text(xl_deg, to_y(y_b), e.name, rotation=90, rotation_mode="anchor", ha="left", va="center",
                    fontfamily=fam[st["fam"]], fontsize=st["size"] * fs, fontweight=st["weight"],
                    fontstyle=st["style"], color=color, zorder=62)
            if e.sub:
                ax.text(xl_deg, to_y(y_b + e.name_w + P["label_name_alt_gap_cm"]), e.sub,
                        rotation=90, rotation_mode="anchor", ha="left", va="center",
                        fontfamily=sans, fontsize=st["alt_size"] * fs, color=C["ink2"], zorder=62)

    # --- massifs ---
    for name, a_min, a_max, pos in SECTORS:
        if a_max < az0 or a_min > az1:
            continue
        mid = 0.5 * (a_min + a_max)
        if pos == "top":
            yb = to_y(ax_h - 0.55 * fs)
            ax.plot([a_min, a_min, a_max, a_max], [yb - 0.12 * fs / s, yb, yb, yb - 0.12 * fs / s],
                    color=C["sector"], lw=0.5, alpha=0.85, zorder=40)
            ax.text(mid, yb + 0.12 * fs / s, spaced(name), ha="center", va="bottom", fontfamily=serif,
                    fontsize=8.2 * fs, fontweight="semibold", color=C["sector"], zorder=62, clip_on=False)
        else:
            yb = to_y(0.62 * fs)
            ax.plot([a_min, a_min, a_max, a_max], [yb + 0.1 * fs / s, yb, yb, yb + 0.1 * fs / s],
                    color=C["cream"], lw=0.5, alpha=0.6, zorder=52)
            ax.text(mid, to_y(0.15 * fs), spaced(name), ha="center", va="bottom", fontfamily=serif,
                    fontsize=7.2 * fs, color=C["cream"], alpha=0.8, zorder=62)

    # --- villes et repères proches dans le bandeau (étiquette recadrée pour rester dans le cadre) ---
    rows_right = [-1e9] * 3
    for az, label, w in sorted(places):
        x = (az - az0) * xcm
        xt = min(max(x, w / 2 + 0.15), ax_w - w / 2 - 0.15)
        row = next((i for i, r in enumerate(rows_right) if xt - w / 2 > r + 0.3), 0)
        rows_right[row] = xt + w / 2
        ax.plot(az, strip_top, marker="^", ms=3.0 * fs, color=C["cream"], zorder=55, clip_on=False)
        ax.text(az0 + xt / xcm, to_y(strip_cm - (0.25 + row * 0.45) * fs), label, ha="center", va="top",
                fontfamily=sans, fontsize=6.8 * fs, color=C["cream"], zorder=62)

    # --- axe : graduations cardinales ---
    step, mstep = P["compass_step_deg"], P["compass_minor_deg"]
    majors = [float(a) for a in np.arange(math.ceil(az0 / step) * step, az1 + 1e-6, step)]
    minors = [float(a) for a in np.arange(math.ceil(az0 / mstep) * mstep, az1 + 1e-6, mstep)]
    ax.set_xlim(az0, az1)
    ax.set_ylim(y_bot, y_top)
    ax.set_xticks(majors)
    ax.set_xticklabels([compass_name(a) + (f"\n{a:g}°" if P["compass_show_degrees"] else "") for a in majors],
                       fontfamily=serif, fontsize=10 * fs, color=C["ink"])
    for tl, a in zip(ax.get_xticklabels(), majors):
        if abs(a - 180.0) < 1e-6:
            tl.set_fontsize(14 * fs)
    ax.set_xticks(minors, minor=True)
    ax.tick_params(axis="x", which="major", length=6 * fs, width=0.7, color=C["ink2"], pad=4)
    ax.tick_params(axis="x", which="minor", length=2.5 * fs, width=0.5, color=C["ink2"])
    ax.set_yticks([])
    for sp in ("top", "right", "left"):
        ax.spines[sp].set_visible(False)
    ax.spines["bottom"].set_color(C["ink2"])
    ax.spines["bottom"].set_linewidth(0.6)

    # --- titre (doré atténué la nuit, filet fin) et pied de page ---
    t_title = fig.text(mg["left"] / W, P["title_y_cm"] / H, spaced(P["title"]), fontfamily=serif,
                       fontsize=P["title_size"], fontweight="semibold", color=C["title"],
                       ha="left", va="baseline")
    if P["title_rule"]:
        bb = t_title.get_window_extent(fig.canvas.get_renderer())
        w_cm = bb.width / fig.dpi * 2.54
        y_rule = (P["title_y_cm"] - 0.38 * fs) / H
        fig.add_artist(Line2D([mg["left"] / W, (mg["left"] + w_cm) / W], [y_rule, y_rule],
                              transform=fig.transFigure, color=C["accent"], lw=0.5, alpha=0.8))
    fig.text(mg["left"] / W, P["sub_y_cm"] / H,
             f"Vue depuis {OBS['place_name']}  ·  {dms(OBS['lat'], 'N', 'S')}  ·  {dms(OBS['lon'], 'E', 'O')}"
             f"  ·  altitude {OBS['alt_m']:.0f} m",
             fontfamily=sans, fontsize=8 * fs, color=C["ink2"], ha="left", va="baseline")
    note = "  ·  pointillés : repère derrière un relief plus proche" if any(e.hidden for e in entries) else ""
    fig.text(1 - mg["right"] / W, P["sub_y_cm"] / H,
             f"Azimuts {az0:.1f}°–{az1:.1f}°  ·  échelle verticale exagérée ×{E:.1f}  ·  données {P['data_credit']}{note}",
             fontfamily=sans, fontsize=7 * fs, color=C["ink2"], ha="right", va="baseline")

    # --- silhouette de l'horizon en filigrane ---
    if show_sil:
        fx, fy, fw, fh = P["footer_sil_cm"]
        sax = fig.add_axes([fx / W, fy / H, fw / W, fh / H])
        sax.axis("off")
        ys = (sil - sil.min()) / max(float(np.ptp(sil)), 1e-9)
        sax.fill_between(az_f, 0, ys, color=C["ink2"], alpha=0.10, lw=0)
        sax.plot(az_f, ys, color=C["ink2"], lw=0.5, alpha=0.7)
        sax.set_xlim(az0, az1)
        sax.set_ylim(-0.05, 1.05)

    # --- cartouche de situation ---
    if show_cart:
        draw_cartouche(fig, P, C, entries, fs, W, H)

    # --- légende : distance à l'horizon (une graduation par strate) ---
    bw, ly = P["legend_width_cm"], P["legend_y_cm"]
    x0_cm = (W - mg["right"]) - bw
    lax = fig.add_axes([x0_cm / W, ly / H, bw / W, 0.22 * fs / H])
    n = len(layers)
    lax.set_xlim(0, n)
    lax.set_ylim(0, 1)
    lax.axis("off")
    for i, rep in enumerate(reps):
        acc = is_acc(spans[i]) and accent_az is not None
        lax.add_patch(Rectangle((i, 0), 1, 1, fc=layer_col(rep), ec=C["accent"] if acc else "none",
                                lw=0.5 if acc else 0))
    lax.add_patch(Rectangle((0, 0), n, 1, fill=False, ec=C["ink2"], lw=0.3))
    for i, km in [(i, spans[i][0]) for i in range(n)] + [(n, spans[-1][1])]:
        fig.text((x0_cm + bw * i / n) / W, (ly - 0.09 * fs) / H, f"{km:g}", fontfamily=sans,
                 fontsize=5.6 * fs, color=C["ink2"], ha="center", va="top")
    fig.text((x0_cm - 0.3) / W, (ly + 0.11 * fs) / H, "DISTANCE À L’HORIZON (km)", fontfamily=sans,
             fontsize=6 * fs, color=C["ink2"], ha="right", va="center")

    fig.add_artist(Rectangle((0.5 / W, 0.5 / H), 1 - 1.0 / W, 1 - 1.0 / H, transform=fig.transFigure,
                             fill=False, ec=C["frame"], lw=0.6))

    # --- export (dossier de sortie, écritures résistantes) ---
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    base = outdir / f"{P['output_base']}_{preset}_{theme}"
    for ext in ("svg", "pdf"):
        p = save_fig(fig, f"{base}.{ext}", dpi=args.dpi, facecolor=fig.get_facecolor())
        print(f"Enregistré : {p}")
    if args.preview:
        p = save_fig(fig, f"{base}_preview.png", dpi=args.preview_dpi, facecolor=fig.get_facecolor())
        print(f"Enregistré : {p} (sans grain)")
    if T["grain"] and not args.no_grain:
        add_grain(fig, T["grain_strength"], T["grain_rgb"])
    p = save_fig(fig, f"{base}.png", dpi=args.dpi, facecolor=fig.get_facecolor())
    print(f"Enregistré : {p}")
    plt.close(fig)

# ==============================================================================
def main():
    ap = argparse.ArgumentParser(description="Poster panorama des Pyrénées")
    ap.add_argument("--preset", default="60x20", help=f"format : {', '.join(PRESETS)} (ou liste, ou all)")
    ap.add_argument("--theme", default="all", help="day | night | all (ou liste)")
    ap.add_argument("--outdir", default="out", help="dossier de sortie (à placer hors d'un dossier synchronisé)")
    ap.add_argument("--cartouche", choices=["on", "off"], default=None,
                    help="force le cartouche de situation (sinon : réglage du thème)")
    ap.add_argument("--silhouette", choices=["on", "off"], default=None,
                    help="force la silhouette en filigrane (sinon : réglage du thème)")
    ap.add_argument("--visibility", choices=["silhouette", "layers"], default=None,
                    help="test de visibilité des repères (layers = expérimental)")
    ap.add_argument("--no-grain", action="store_true")
    ap.add_argument("--dpi", type=int, default=OBS["dpi"])
    ap.add_argument("--preview", action="store_true", help="exporte aussi un PNG léger sans grain")
    ap.add_argument("--preview-dpi", type=int, default=100)
    ap.add_argument("--discover", action="store_true", help="liste les églises / châteaux d'eau proches puis quitte")
    args = ap.parse_args()

    if args.discover:
        discover(POSTER)
        return
    presets = list(PRESETS) if args.preset == "all" else [p.strip() for p in args.preset.split(",")]
    themes = list(THEMES) if args.theme == "all" else [t.strip() for t in args.theme.split(",")]
    for name, pool in [(p, PRESETS) for p in presets] + [(t, THEMES) for t in themes]:
        if name not in pool:
            raise SystemExit(f"Inconnu : {name}. Disponibles : {', '.join(pool)}")
    for preset in presets:
        P = {**POSTER, **PRESETS[preset]}
        if args.visibility:
            P["visibility"] = args.visibility
        D = prepare(P)
        for th in themes:
            render(D, P, preset, th, args)

if __name__ == "__main__":
    main()
