# poster_v10.py — poster Pyrénées : thèmes (jour / nuit), boussole, légende de distance
# Dépend de : panorama_pyrennees.py, dem_local.py, peaks_osm.json, fonts/*.ttf (facultatif)
# Utilisation :
#  python .\poster_v10.py --theme all --preview      # jour + nuit, avec aperçus légers sans grain
#  python .\poster_v10.py --theme night --no-grain
from __future__ import annotations

import argparse
import difflib
import json
import logging
import math
import re
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager
from matplotlib.colors import to_rgb
from matplotlib.patches import Polygon, Rectangle
from scipy.interpolate import PchipInterpolator
from scipy.signal import find_peaks

from panorama_pyrennees import (
    CONFIG, LANDMARKS, SECTOR_BANDS, Landmark,
    bearing_and_distance, destination_point, elevation_angle_deg,
)
from dem_local import fetch_elevations_local

logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)

# ==============================================================================
# PARAMÈTRES COMMUNS (identiques pour tous les thèmes)
# ==============================================================================
POSTER = {
    "poster_cm": (60.0, 20.0),
    "margins_cm": dict(left=1.6, right=1.6, bottom=3.4, top=1.0),
    "strip_cm": 1.9,                  # hauteur du bandeau du bas (était 2.6)
    "sector_headroom_cm": 1.5,
    "exaggeration": None,             # None = auto, plafonné par exaggeration_max
    "exaggeration_max": 6.5,
    "valley_pad_deg": 0.15,

    # Strates de distance
    "layer_edges_km": [0, 6, 12, 20, 30, 42, 55, 70, 85, 100, 118, 140, 165],
    "smooth_sigma": 0.7,
    "upsample": 5,
    "haze_length_km": 75.0,
    "mist_depth_cm": 1.8,
    "mist_strength": 0.55,
    "relief_depth_cm": 2.2,           # profondeur sur laquelle agit la lumière rasante
    "echo_n": 6,                      # lignes d'écho sous les crêtes proches
    "echo_gap_cm": 0.16,

    # Étiquettes en éventail
    "label_gap_cm": 0.18,
    "label_name_alt_gap_cm": 0.14,
    "label_pad_cm": 0.10,
    "fan_cm": 1.4,
    "show_secondary": True,

    # Calage sur le MNT / repères
    "geo_snap_radius_m": 1500,
    "geo_snap_alt_tol_m": 60,
    "hidden_tol_deg": 0.12,
    "hidden_policy": "drop_secondary",   # "keep" | "drop_secondary" | "drop"
    "osm_peaks_file": "peaks_osm.json",
    "osm_resolve_radius_m": 20000,
    "osm_resolve_alt_tol_m": 60,
    "cand_prominence_deg": 0.08,
    "fill_gap_deg": 1.6,
    "max_auto": 30,

    # Boussole
    "compass_step_deg": 22.5,         # grandes graduations nommées (SSE, S, SSO...)
    "compass_minor_deg": 5.0,
    "compass_show_degrees": False,    # True : ajoute "180°" sous le nom cardinal

    # Textes
    "serif": ["Cormorant Garamond", "EB Garamond", "Playfair Display", "Libre Baskerville", "Georgia", "DejaVu Serif"],
    "sans": ["Lato", "Source Sans 3", "Helvetica Neue", "Arial", "DejaVu Sans"],
    "title": "LES PYRÉNÉES",
    "place_name": "Cintegabelle",
    "data_credit": "Copernicus GLO-30",
    "legend_width_cm": 9.0,
    "output_base": "pyrenees_poster",
}

# ==============================================================================
# THÈMES : ajoute le tien en copiant un bloc
# ==============================================================================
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
        ),
        relief_light=0.34, light_dir=1,                      # lumière venant de la gauche (est)
        glow_az=146.0, glow_width_deg=18.0, glow_strength=0.75, glow_height_cm=3.2,
        stars=0,
        grain=True, grain_strength=0.05, grain_rgb=40,
    ),
    "night": dict(
        colors=dict(
            paper="#0C1520", frame="#8896A8",
            sky_top="#070D17", sky_mid="#122033", sky_horizon="#27405C",
            glow="#D9A070", haze="#2A3E58", near="#050A10",
            rim="#F0D9AE", light="#EBD3A8", shade="#010306",
            ground="#04080C", ground_bottom="#16222F",
            ink="#F0E8D6", ink2="#9FB1C4", ski="#80D3DB", site="#EBA574",
            sector="#E4C27C", cream="#E3DCCB",
        ),
        relief_light=0.30, light_dir=-1,                     # crépuscule à droite (ouest)
        glow_az=222.0, glow_width_deg=22.0, glow_strength=0.60, glow_height_cm=3.5,
        stars=450,
        grain=True, grain_strength=0.045, grain_rgb=235,
    ),
}

EXTRA_LANDMARKS = [
    Landmark("Château de Montségur", 42.8740, 1.8330, 1216, "site"),
    Landmark("Foix", 42.9650, 1.6054, 400, "place"),
    Landmark("Le Mas-d'Azil", 43.0786, 1.3617, 290, "place"),
    Landmark("Saint-Girons", 42.9855, 1.1455, 400, "place"),
]
RENAME = {"Ax les Thermes": "Ax 3 Domaines"}

STYLE = {
    "primary":   dict(fam="serif", size=8.2, weight="semibold", style="normal", color="ink",  alt_size=6.6, stem_lw=0.55),
    "secondary": dict(fam="serif", size=6.6, weight="normal",   style="italic", color="ink2", alt_size=5.6, stem_lw=0.40),
    "ski":       dict(fam="sans",  size=6.8, weight="semibold", style="normal", color="ski",  alt_size=5.8, stem_lw=0.50),
    "site":      dict(fam="serif", size=7.6, weight="semibold", style="italic", color="site", alt_size=6.2, stem_lw=0.50),
}
STYLE["auto"] = STYLE["secondary"]

_STOP = {"pic", "pica", "tuc", "mont", "puig", "cap", "roc", "rocher", "rochers", "tosa", "sarrat",
         "de", "del", "dels", "la", "le", "les", "el", "l", "d", "du", "des", "ski"}

# ==============================================================================
# OUTILS
# ==============================================================================
for _f in Path("fonts").glob("*.ttf"):
    font_manager.fontManager.addfont(str(_f))

def pick_font(candidates):
    names = {f.name for f in font_manager.fontManager.ttflist}
    return next((c for c in candidates if c in names), candidates[-1])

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

def upsample(x, y, x_fine):
    return PchipInterpolator(x, y)(x_fine)

def dms(v, pos, neg):
    h = pos if v >= 0 else neg
    v = abs(v)
    d = int(v)
    m = int((v - d) * 60)
    s = int(round(((v - d) * 60 - m) * 60))
    return f"{d}°{m:02d}’{s:02d}” {h}"          # ’ ” : présents dans Lato (contrairement à ′ ″)

def spaced(text):
    return "   ".join(" ".join(w) for w in text.split(" "))

def fmt_alt(alt):
    return f"{int(alt):,}".replace(",", "\u00a0") + "\u00a0m"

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

def _tokens(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.findall(r"[a-z0-9]+", s)

def _key(s):
    t = [w for w in _tokens(s) if w not in _STOP]
    return " ".join(t or _tokens(s))

def _same_name(a, b):
    ka, kb = _key(a), _key(b)
    sa, sb = set(ka.split()), set(kb.split())
    return ka == kb or bool(sa and sb and (sa <= sb or sb <= sa)) \
        or difflib.SequenceMatcher(None, ka, kb).ratio() >= 0.85

def osm_resolve(lm, osm):
    k, c = 111_320.0, math.cos(math.radians(lm.lat))
    best = None
    for la, lo, name, ele in osm:
        d = math.hypot((la - lm.lat) * k, (lo - lm.lon) * k * c)
        if d > POSTER["osm_resolve_radius_m"] or not _same_name(lm.name, name):
            continue
        dz = 0.0 if math.isnan(ele) else abs(ele - lm.alt_m)
        if dz > POSTER["osm_resolve_alt_tol_m"]:
            continue
        score = d + 8.0 * dz
        if best is None or score < best[0]:
            best = (score, la, lo, ele, name, d)
    return best

@dataclass
class Entry:
    name: str
    alt: int
    kind: str
    az: float
    anchor: float
    name_w: float = 0.0
    alt_w: float = 0.0
    line_h: float = 0.0
    hidden: bool = False

    @property
    def len_cm(self):
        return self.name_w + (POSTER["label_name_alt_gap_cm"] + self.alt_w if self.alt_w else 0.0)

# ==============================================================================
# MNT : calage des sommets, crêtes candidates, noms OSM
# ==============================================================================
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

def load_osm_peaks(path):
    p = Path(path)
    if not p.exists():
        return []
    out = []
    for el in json.loads(p.read_text(encoding="utf-8")).get("elements", []):
        tags = el.get("tags", {})
        if "name" not in tags or "lat" not in el:
            continue
        try:
            ele = float(str(tags.get("ele", "")).replace(",", ".").split()[0])
        except (ValueError, IndexError):
            ele = float("nan")
        out.append((el["lat"], el["lon"], tags["name"], ele))
    return out

def match_osm(lat, lon, alt, osm, max_m=1200.0):
    best, best_score = None, 1e9
    k, c = 111_320.0, math.cos(math.radians(lat))
    for la, lo, name, ele in osm:
        d = math.hypot((la - lat) * k, (lo - lon) * k * c)
        if d > max_m or (not math.isnan(ele) and abs(ele - alt) > 80):
            continue
        sc = d + (0.0 if math.isnan(ele) else abs(ele - alt))
        if sc < best_score:
            best, best_score = (name, ele), sc
    return best

def crest_candidates(azs, ds, ang, elev, az_f, sil):
    pk, _ = find_peaks(sil, prominence=POSTER["cand_prominence_deg"])
    out = []
    for j in pk:
        az = float(az_f[j])
        i = int(np.argmin(np.abs(azs - az)))
        k = int(np.argmax(ang[i]))
        lat, lon = destination_point(CONFIG["obs_lat"], CONFIG["obs_lon"], float(azs[i]), float(ds[k]))
        out.append(dict(az=az, dist=float(ds[k]), lat=lat, lon=lon, alt=float(elev[i, k])))
    return out

def compute_angle_matrix():
    az0, az1, step = CONFIG["az_start_deg"], CONFIG["az_end_deg"], CONFIG["az_step_deg"]
    azs = np.arange(az0, az1 + step / 2, step)
    ds = np.arange(CONFIG["dist_step_m"], CONFIG["max_dist_m"] + CONFIG["dist_step_m"] / 2, CONFIG["dist_step_m"])
    pts = [destination_point(CONFIG["obs_lat"], CONFIG["obs_lon"], float(a), float(d)) for a in azs for d in ds]
    elev = np.array(fetch_elevations_local(pts), dtype=float).reshape(len(azs), len(ds))
    drop = (1.0 - CONFIG["refraction_k"]) * ds**2 / (2.0 * CONFIG["earth_radius_m"])
    ang = np.degrees(np.arctan2(elev - drop[None, :] - CONFIG["obs_alt_m"], ds[None, :]))
    return azs, ds, ang, elev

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

# ==============================================================================
# PRÉPARATION DES DONNÉES (une seule fois, indépendante du thème)
# ==============================================================================
def prepare():
    P = POSTER
    serif, sans = pick_font(P["serif"]), pick_font(P["sans"])
    fam = {"serif": serif, "sans": sans}
    print(f"Polices : serif={serif}, sans={sans}")
    plt.rcParams["svg.fonttype"] = "path"
    plt.rcParams["pdf.fonttype"] = 42

    obs_lat, obs_lon, obs_alt = CONFIG["obs_lat"], CONFIG["obs_lon"], CONFIG["obs_alt_m"]
    az0, az1 = CONFIG["az_start_deg"], CONFIG["az_end_deg"]
    azs, ds, ang, elev = compute_angle_matrix()
    az_f = np.linspace(az0, az1, (len(azs) - 1) * P["upsample"] + 1)
    osm = load_osm_peaks(P["osm_peaks_file"])

    # --- strates ---
    edges = np.array(P["layer_edges_km"], dtype=float) * 1000.0
    layers, reps, spans = [], [], []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (ds > lo) & (ds <= hi)
        if m.any():
            layers.append(upsample(azs, smooth(ang[:, m].max(axis=1), P["smooth_sigma"]), az_f))
            reps.append(0.5 * (lo + hi))
            spans.append((lo / 1000.0, hi / 1000.0))
    sil = np.max(layers, axis=0)

    # --- figure de mesure des textes ---
    W, H = P["poster_cm"]
    mfig = plt.figure(figsize=(W / 2.54, H / 2.54), dpi=CONFIG["dpi"])
    renderer = mfig.canvas.get_renderer()

    def text_w(s, family, size, weight="normal", style="normal"):
        t = mfig.text(0, 0, s, fontfamily=family, fontsize=size, fontweight=weight, fontstyle=style)
        w = t.get_window_extent(renderer).width
        t.remove()
        return w / mfig.dpi * 2.54

    # --- repères ---
    def make_entry(lm, refine, osm_list=()):
        lat, lon, alt = lm.lat, lm.lon, float(lm.alt_m)
        status, radius, alt_ref = "", P["geo_snap_radius_m"], alt
        if refine and osm_list and lm.tier in ("primary", "secondary"):
            hit = osm_resolve(lm, osm_list)
            if hit:
                _, lat, lon, _, oname, d = hit
                status = f"OSM «{oname}» à {d / 1000:.1f} km de ta coordonnée → {lat:.4f}, {lon:.4f} ; "
                radius, alt_ref = 400, None
        az, dist = bearing_and_distance(obs_lat, obs_lon, lat, lon)
        if not (az0 - 1.0 <= az <= az1 + 1.0):
            return None
        if refine and lm.tier in ("primary", "secondary") and radius > 0:
            la, lo, el, shift = refine_summit(lat, lon, alt_ref, radius)
            if abs(el - alt) <= P["geo_snap_alt_tol_m"]:
                lat, lon, alt = la, lo, el
                status += f"calé de {shift:4.0f} m (alt MNT {el:5.0f} vs {lm.alt_m})"
            else:
                status += f"⚠ À VÉRIFIER : alt MNT {el:.0f} m vs {lm.alt_m} m (coordonnées gardées)"
            az, dist = bearing_and_distance(obs_lat, obs_lon, lat, lon)
        if not (az0 <= az <= az1):
            return None
        sil_at = float(np.interp(az, az_f, sil))
        hidden = elevation_angle_deg(obs_alt, alt, dist) < sil_at - P["hidden_tol_deg"]
        print(f"    {lm.name:26s} az={az:7.2f}° d={dist / 1000:5.1f} km  {status}"
              f"{'  [masqué par un relief plus proche]' if hidden else ''}")
        pol = P["hidden_policy"]
        if hidden and (pol == "drop" or (pol == "drop_secondary" and lm.tier in ("secondary", "auto"))):
            return None
        st = STYLE[lm.tier]
        label = f"Ski · {lm.name}" if lm.tier == "ski" else lm.name
        e = Entry(label, int(lm.alt_m), lm.tier, az, sil_at, hidden=hidden)
        e.name_w = text_w(label, fam[st["fam"]], st["size"], st["weight"], st["style"])
        e.alt_w = text_w(fmt_alt(lm.alt_m), sans, st["alt_size"]) if lm.tier != "ski" else 0.0
        e.line_h = st["size"] * 1.25 / 72 * 2.54
        return e

    landmarks = [replace(lm, name=RENAME.get(lm.name, lm.name)) for lm in LANDMARKS] + EXTRA_LANDMARKS
    entries: list[Entry] = []
    places = []
    for lm in landmarks:
        if lm.tier == "place":
            az, dist = bearing_and_distance(obs_lat, obs_lon, lm.lat, lm.lon)
            if az0 <= az <= az1:
                label = f"{lm.name}  ·  {dist / 1000:.0f} km"
                places.append((az, label, text_w(label, sans, 6.8)))
            continue
        if lm.tier == "secondary" and not P["show_secondary"]:
            continue
        e = make_entry(lm, True, osm)
        if e:
            entries.append(e)
    n_manual = len(entries)

    # --- comblement des trous ---
    print(f"Crêtes candidates (trous > {P['fill_gap_deg']}°) — OSM : {len(osm)} sommets nommés chargés")
    taken = [e.az for e in entries]
    taken_u, unnamed, n_auto = [], [], 0
    for c in sorted(crest_candidates(azs, ds, ang, elev, az_f, sil), key=lambda c: -c["alt"]):
        if n_auto >= P["max_auto"]:
            break
        if min((abs(c["az"] - a) for a in taken), default=999.0) < P["fill_gap_deg"]:
            continue
        la, lo, el, _ = refine_summit(c["lat"], c["lon"], None, 800.0)
        hit = match_osm(la, lo, el, osm) if osm else None
        if hit:
            alt_lbl = int(round(el if math.isnan(hit[1]) else hit[1]))
            e = make_entry(Landmark(hit[0], la, lo, alt_lbl, "auto"), False)
            if e:
                entries.append(e)
                taken.append(e.az)
                n_auto += 1
        elif min((abs(c["az"] - a) for a in taken_u), default=999.0) >= P["fill_gap_deg"]:
            taken_u.append(c["az"])
            unnamed.append((c["az"], c["dist"] / 1000.0, el, la, lo))
    if unnamed:
        print("  Crêtes à nommer (sans correspondance OSM) :")
        for az, dk, el, la, lo in sorted(unnamed)[:30]:
            print(f"    az={az:7.2f}°  d={dk:5.1f} km  alt≈{el:5.0f} m  lat={la:.4f} lon={lo:.4f}")
    entries.sort(key=lambda e: e.az)
    print(f"{len(entries)} étiquettes ({n_manual} manuelles, {n_auto} automatiques)")
    plt.close(mfig)

    return dict(serif=serif, sans=sans, az_f=az_f, sil=sil, layers=layers, reps=reps, spans=spans,
                entries=entries, places=places)

# ==============================================================================
# RENDU D'UN THÈME
# ==============================================================================
def render(D, theme, args):
    P, T = POSTER, THEMES[theme]
    C = T["colors"]
    serif, sans = D["serif"], D["sans"]
    fam = {"serif": serif, "sans": sans}
    az_f, sil, layers, reps, spans = D["az_f"], D["sil"], D["layers"], D["reps"], D["spans"]
    entries, places = D["entries"], D["places"]
    obs_lat, obs_lon, obs_alt = CONFIG["obs_lat"], CONFIG["obs_lon"], CONFIG["obs_alt_m"]
    az0, az1 = CONFIG["az_start_deg"], CONFIG["az_end_deg"]
    print(f"\n=== Thème « {theme} » ===")

    # --- page ---
    W, H = P["poster_cm"]
    mg = P["margins_cm"]
    ax_w, ax_h = W - mg["left"] - mg["right"], H - mg["bottom"] - mg["top"]
    xcm = ax_w / (az1 - az0)
    fig = plt.figure(figsize=(W / 2.54, H / 2.54), dpi=CONFIG["dpi"], facecolor=C["paper"])
    ax = fig.add_axes([mg["left"] / W, mg["bottom"] / H, ax_w / W, ax_h / H])
    ax.set_facecolor(C["paper"])

    # --- exagération verticale ---
    y_min = float(sil.min()) - P["valley_pad_deg"]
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
    u = np.clip((y_top - ys_s) / max(y_top - y_ref, 1e-6), 0, 1)[:, None, None]      # (ny,1,1)
    a = np.clip(u / 0.5, 0, 1)
    b = np.clip((u - 0.5) / 0.5, 0, 1) ** 1.5
    base = lerp(lerp(C["sky_top"], C["sky_mid"], a), C["sky_horizon"], b)           # (ny,1,3)
    crest_x = np.interp(xs_s, az_f, sil)
    d_cm = np.clip((ys_s[:, None] - crest_x[None, :]) * s, 0, None)                  # cm au-dessus de la crête
    gx = np.exp(-0.5 * ((xs_s - T["glow_az"]) / T["glow_width_deg"]) ** 2)[None, :]
    g = (T["glow_strength"] * gx * np.exp(-d_cm / T["glow_height_cm"]))[..., None]
    sky = base * (1 - g) + np.array(to_rgb(C["glow"])) * g
    ax.imshow(sky, extent=(az0, az1, y_bot, y_top), aspect="auto", origin="upper", zorder=0)

    # --- étoiles (thème nuit) ---
    if T["stars"]:
        rng = np.random.default_rng(11)
        n = T["stars"]
        sx = rng.uniform(az0, az1, n)
        sy_cm = rng.uniform(0, ax_h, n)
        sy = to_y(sy_cm)
        above_cm = (sy - np.interp(sx, az_f, sil)) * s
        keep = above_cm > 0.3
        alpha = rng.uniform(0.25, 0.9, n) * np.clip(above_cm / 3.0, 0, 1)
        cols = np.column_stack([np.tile(to_rgb(C["cream"]), (n, 1)), alpha])
        ax.scatter(sx[keep], sy[keep], s=rng.uniform(0.15, 1.5, n)[keep], c=cols[keep],
                   linewidths=0, zorder=1)

    # --- strates, du lointain au proche ---
    L = P["haze_length_km"] * 1000.0
    layer_tfar = lambda rep: 1.0 - math.exp(-rep / L)
    layer_col = lambda rep: lerp(C["near"], C["haze"], layer_tfar(rep) ** 0.9)
    nx, ny = 400, 64
    xs_img = np.linspace(az0, az1, nx)
    ys_img = np.linspace(y_top, y_bot, ny)
    light_rgb, shade_rgb = np.array(to_rgb(C["light"])), np.array(to_rgb(C["shade"]))
    haze_rgb = np.array(to_rgb(C["haze"]))
    for rank, idx in enumerate(reversed(range(len(layers)))):
        crest = layers[idx]
        tfar = layer_tfar(reps[idx])
        col = layer_col(reps[idx])
        z = 10 + rank * 2
        c_img = np.interp(xs_img, az_f, crest)
        depth_cm = (c_img[None, :] - ys_img[:, None]) * s
        k = np.clip(depth_cm / P["mist_depth_cm"], 0, 1) ** 1.3 * P["mist_strength"] * (0.35 + 0.65 * tfar)
        img = col[None, None, :] * (1 - k[..., None]) + haze_rgb[None, None, :] * k[..., None]
        # lumière rasante
        slope = np.gradient(smooth(c_img, 2.0), xs_img[1] - xs_img[0])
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
        if tfar < 0.55:   # lignes d'écho (effet gravure) sur les plans proches
            for j in range(1, P["echo_n"] + 1):
                ax.plot(az_f, crest - j * P["echo_gap_cm"] / s, color=lerp(col, C["ink"], 0.25), lw=0.3,
                        alpha=0.45 * (1 - j / (P["echo_n"] + 1)), zorder=z + 0.5)

    # --- bandeau du bas : dégradé léger ---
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
            if e.kind in ("ski", "site"):
                ax.plot(e.az, e.anchor, marker="D" if e.kind == "ski" else "^", ms=2.8, color=color,
                        markerfacecolor="none" if e.hidden else color, markeredgecolor=color,
                        markeredgewidth=0.5, zorder=61)
            ax.text(xl_deg, to_y(y_b), e.name, rotation=90, rotation_mode="anchor", ha="left", va="center",
                    fontfamily=fam[st["fam"]], fontsize=st["size"], fontweight=st["weight"],
                    fontstyle=st["style"], color=color, zorder=62)
            if e.alt_w:
                ax.text(xl_deg, to_y(y_b + e.name_w + P["label_name_alt_gap_cm"]), fmt_alt(e.alt),
                        rotation=90, rotation_mode="anchor", ha="left", va="center",
                        fontfamily=sans, fontsize=st["alt_size"], color=C["ink2"], zorder=62)

    # --- massifs ---
    for sec in SECTOR_BANDS:
        mid = 0.5 * (sec.az_min + sec.az_max)
        if sec.y_pos == "top":
            yb = to_y(ax_h - 0.55)
            ax.plot([sec.az_min, sec.az_min, sec.az_max, sec.az_max],
                    [yb - 0.12 / s, yb, yb, yb - 0.12 / s], color=C["sector"], lw=0.5, alpha=0.85, zorder=40)
            ax.text(mid, yb + 0.12 / s, spaced(sec.name), ha="center", va="bottom", fontfamily=serif,
                    fontsize=8.2, fontweight="semibold", color=C["sector"], zorder=62, clip_on=False)
        else:   # dans le bandeau du bas
            yb = to_y(0.62)
            ax.plot([sec.az_min, sec.az_min, sec.az_max, sec.az_max],
                    [yb + 0.1 / s, yb, yb, yb + 0.1 / s], color=C["cream"], lw=0.5, alpha=0.6, zorder=52)
            ax.text(mid, to_y(0.15), spaced(sec.name), ha="center", va="bottom", fontfamily=serif,
                    fontsize=7.2, color=C["cream"], alpha=0.8, zorder=62)

    # --- villes en contrebas ---
    rows_right = [-1e9] * 3
    for az, label, w in sorted(places):
        x = (az - az0) * xcm
        row = next((i for i, r in enumerate(rows_right) if x - w / 2 > r + 0.3), 0)
        rows_right[row] = x + w / 2
        ax.plot(az, strip_top, marker="^", ms=3.0, color=C["cream"], zorder=55, clip_on=False)
        ax.text(az, to_y(strip_cm - 0.25 - row * 0.45), label, ha="center", va="top", fontfamily=sans,
                fontsize=6.8, color=C["cream"], zorder=62)

    # --- axe : graduations cardinales ---
    step, mstep = P["compass_step_deg"], P["compass_minor_deg"]
    majors = [float(a) for a in np.arange(math.ceil(az0 / step) * step, az1 + 1e-6, step)]
    minors = [float(a) for a in np.arange(math.ceil(az0 / mstep) * mstep, az1 + 1e-6, mstep)]
    ax.set_xlim(az0, az1)
    ax.set_ylim(y_bot, y_top)
    ax.set_xticks(majors)
    ax.set_xticklabels([compass_name(a) + (f"\n{a:g}°" if P["compass_show_degrees"] else "") for a in majors],
                       fontfamily=serif, fontsize=10, color=C["ink"])
    for tl, a in zip(ax.get_xticklabels(), majors):
        if abs(a - 180.0) < 1e-6:
            tl.set_fontsize(14)
    ax.set_xticks(minors, minor=True)
    ax.tick_params(axis="x", which="major", length=6, width=0.7, color=C["ink2"], pad=4)
    ax.tick_params(axis="x", which="minor", length=2.5, width=0.5, color=C["ink2"])
    ax.set_yticks([])
    for sp in ("top", "right", "left"):
        ax.spines[sp].set_visible(False)
    ax.spines["bottom"].set_color(C["ink2"])
    ax.spines["bottom"].set_linewidth(0.6)

    # --- titre, pied de page ---
    fig.text(mg["left"] / W, 1.85 / H, spaced(P["title"]), fontfamily=serif, fontsize=21,
             fontweight="semibold", color=C["ink"], ha="left", va="baseline")
    fig.text(mg["left"] / W, 0.95 / H,
             f"Vue depuis {P['place_name']}  ·  {dms(obs_lat, 'N', 'S')}  ·  {dms(obs_lon, 'E', 'O')}  ·  altitude {obs_alt:.0f} m",
             fontfamily=sans, fontsize=8, color=C["ink2"], ha="left", va="baseline")
    note = "  ·  pointillés : repère derrière un relief plus proche" if any(e.hidden for e in entries) else ""
    fig.text(1 - mg["right"] / W, 0.95 / H,
             f"Azimuts {az0:.1f}°–{az1:.1f}°  ·  échelle verticale exagérée ×{E:.1f}  ·  données {P['data_credit']}{note}",
             fontfamily=sans, fontsize=7, color=C["ink2"], ha="right", va="baseline")

    # --- légende : distance à l'horizon ---
    bw = P["legend_width_cm"]
    x1_cm = W - mg["right"]
    x0_cm = x1_cm - bw
    lax = fig.add_axes([x0_cm / W, 1.75 / H, bw / W, 0.22 / H])
    n = len(layers)
    lax.set_xlim(0, n)
    lax.set_ylim(0, 1)
    lax.axis("off")
    for i, rep in enumerate(reps):
        lax.add_patch(Rectangle((i, 0), 1, 1, fc=layer_col(rep), ec="none"))
    lax.add_patch(Rectangle((0, 0), n, 1, fill=False, ec=C["ink2"], lw=0.3))
    ticks = [(i, spans[i][0]) for i in range(0, n, 2)] + [(n, spans[-1][1])]
    for i, km in ticks:
        fig.text((x0_cm + bw * i / n) / W, 1.66 / H, f"{km:g}", fontfamily=sans, fontsize=6,
                 color=C["ink2"], ha="center", va="top")
    fig.text((x0_cm - 0.3) / W, 1.86 / H, "DISTANCE À L’HORIZON (km)", fontfamily=sans, fontsize=6,
             color=C["ink2"], ha="right", va="center")

    fig.add_artist(Rectangle((0.5 / W, 0.5 / H), 1 - 1.0 / W, 1 - 1.0 / H, transform=fig.transFigure,
                             fill=False, ec=C["frame"], lw=0.6))

    # --- export ---
    tag = f"{int(min(W, H))}x{int(max(W, H))}"
    base = f"{P['output_base']}_{tag}_{theme}"
    for ext in ("svg", "pdf"):
        fig.savefig(f"{base}.{ext}", dpi=args.dpi, facecolor=fig.get_facecolor())
        print(f"Enregistré : {base}.{ext}")
    if args.preview:
        fig.savefig(f"{base}_preview.png", dpi=args.preview_dpi, facecolor=fig.get_facecolor())
        print(f"Enregistré : {base}_preview.png (sans grain)")
    if T["grain"] and not args.no_grain:
        add_grain(fig, T["grain_strength"], T["grain_rgb"])
    fig.savefig(f"{base}.png", dpi=args.dpi, facecolor=fig.get_facecolor())
    print(f"Enregistré : {base}.png")
    plt.close(fig)

# ==============================================================================
def main():
    ap = argparse.ArgumentParser(description="Poster panorama des Pyrénées")
    ap.add_argument("--theme", default="all", help="day | night | all (ou liste : day,night)")
    ap.add_argument("--no-grain", action="store_true", help="désactive le grain sur le PNG")
    ap.add_argument("--dpi", type=int, default=CONFIG["dpi"])
    ap.add_argument("--preview", action="store_true", help="exporte aussi un PNG léger sans grain")
    ap.add_argument("--preview-dpi", type=int, default=100)
    args = ap.parse_args()
    names = list(THEMES) if args.theme == "all" else [t.strip() for t in args.theme.split(",")]
    for n in names:
        if n not in THEMES:
            raise SystemExit(f"Thème inconnu : {n}. Disponibles : {', '.join(THEMES)}")
    D = prepare()
    for n in names:
        render(D, n, args)

if __name__ == "__main__":
    main()
