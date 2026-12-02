# poster_v9.py — v8 + géo-calage des sommets sur le MNT, étiquettes en éventail, comblement des trous
from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, replace
from pathlib import Path
import re, unicodedata, difflib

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

logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)  # coupe les "findfont: semibold"

# ==============================================================================
# PARAMÈTRES
# ==============================================================================
POSTER = {
    "poster_cm": (60.0, 20.0),
    "margins_cm": dict(left=1.6, right=1.6, bottom=3.4, top=1.0),
    "strip_cm": 2.6,
    "sector_headroom_cm": 1.5,
    "exaggeration": None,            # None = auto (plafonné par exaggeration_max)
    "exaggeration_max": 6.0,
    "valley_pad_deg": 0.15,

    "layer_edges_km": [0, 6, 12, 20, 30, 42, 55, 70, 85, 100, 118, 140, 165],
    "smooth_sigma": 0.7,
    "upsample": 5,
    "haze_length_km": 75.0,
    "mist_depth_cm": 1.8,
    "mist_strength": 0.55,

    # Étiquettes en éventail
    "label_gap_cm": 0.18,
    "label_name_alt_gap_cm": 0.14,
    "label_pad_cm": 0.10,            # espace mini entre deux étiquettes voisines
    "fan_cm": 1.4,                   # hauteur de la zone de diagonales
    "show_secondary": True,

    # Calage des sommets sur le MNT
    "geo_snap_radius_m": 1500,       # 0 = désactivé
    "geo_snap_alt_tol_m": 60,        # au-delà : coordonnées gardées + avertissement
    "hidden_tol_deg": 0.12,
    "hidden_policy": "keep",         # "keep" | "drop_secondary" | "drop"

    # Comblement des trous (crêtes détectées + noms OSM)
    "osm_peaks_file": "peaks_osm.json",
    "cand_prominence_deg": 0.08,
    "fill_gap_deg": 1.6,             # on ne comble les trous finement
    "max_auto": 30,

    "hidden_policy": "drop_secondary",   # supprime les secondaires masqués ; stations/Montségur gardés en pointillés
    "osm_resolve_radius_m": 20000,
    "osm_resolve_alt_tol_m": 60,

    "colors": dict(
        paper="#FBF9F5", sky_top="#F8F5EE", sky_horizon="#E6ECF2", haze="#DCE5EE",
        near="#25323F", ground="#18222B", ink="#17212B", ink2="#5E6B78",
        ski="#1E6B7B", site="#9A4B2F", cream="#EDE8DC", sector="#1E6B7B",
        sector_bottom="#9FB3C3",
        sky_mid="#ECEFF2", glow="#F4D9BC", light="#FFF3E2", shade="#1B2733"
    ),
    "serif": ["Cormorant Garamond", "EB Garamond", "Playfair Display", "Libre Baskerville", "Georgia", "DejaVu Serif"],
    "sans": ["Lato", "Source Sans 3", "Helvetica Neue", "Arial", "DejaVu Sans"],

    "title": "LES PYRÉNÉES",
    "place_name": "Cintegabelle",
    "data_credit": "Copernicus GLO-30",
    "output_base": "pyrenees_poster_A_20x60",

    "relief_light": 0.14, "echo_n": 5, "echo_gap_cm": 0.14, "grain": False,
    "glow_az": 146.0, "glow_width_deg": 16.0, "glow_strength": 0.6, "glow_height_deg": 0.7,
}

_STOP = {"pic", "pica", "tuc", "mont", "puig", "cap", "roc", "rocher", "rochers", "tosa", "sarrat",
         "de", "del", "dels", "la", "le", "les", "el", "l", "d", "du", "des", "ski"}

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

# ==============================================================================
# OUTILS
# ==============================================================================
for f in Path("fonts").glob("*.ttf"):
    font_manager.fontManager.addfont(str(f))

def pick_font(candidates):
    names = {f.name for f in font_manager.fontManager.ttflist}
    return next((c for c in candidates if c in names), candidates[-1])

def lerp(c1, c2, t):
    a = np.array(to_rgb(c1) if isinstance(c1, str) else c1)
    b = np.array(to_rgb(c2) if isinstance(c2, str) else c2)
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
    return f"{d}°{m:02d}′{s:02d}″ {h}"

def spaced(text):
    return "   ".join(" ".join(w) for w in text.split(" "))

def fmt_alt(alt):
    return f"{int(alt):,}".replace(",", "\u00a0") + "\u00a0m"

def spread_positions(x, gaps):
    """Positions au plus près de x (moindres carrés) avec x[i+1]-x[i] >= gaps[i] (régression isotone)."""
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
    """Point du MNT proche de (lat0, lon0) dont l'altitude colle à alt (ou le plus haut si alt=None)."""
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

def add_grain(fig, strength=0.05, ppi=150, seed=7):
    w_in, h_in = fig.get_size_inches()
    nx, ny = int(w_in * ppi), int(h_in * ppi)
    a = np.clip(np.random.default_rng(seed).normal(strength * 0.6, strength * 0.5, (ny, nx)), 0, 0.12)
    rgba = np.zeros((ny, nx, 4), np.uint8)
    rgba[..., :3] = 40
    rgba[..., 3] = (a * 255).astype(np.uint8)
    g = fig.add_axes([0, 0, 1, 1], zorder=100)
    g.axis("off")
    g.imshow(rgba, aspect="auto", interpolation="bilinear")

# ==============================================================================
# RENDU
# ==============================================================================
def render():
    P, C = POSTER, POSTER["colors"]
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
    layers, reps = [], []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (ds > lo) & (ds <= hi)
        if m.any():
            layers.append(upsample(azs, smooth(ang[:, m].max(axis=1), P["smooth_sigma"]), az_f))
            reps.append(0.5 * (lo + hi))
    sil = np.max(layers, axis=0)

    # --- page ---
    W, H = P["poster_cm"]
    mg = P["margins_cm"]
    ax_w, ax_h = W - mg["left"] - mg["right"], H - mg["bottom"] - mg["top"]
    xcm = ax_w / (az1 - az0)
    fig = plt.figure(figsize=(W / 2.54, H / 2.54), dpi=CONFIG["dpi"], facecolor=C["paper"])
    ax = fig.add_axes([mg["left"] / W, mg["bottom"] / H, ax_w / W, ax_h / H])
    renderer = fig.canvas.get_renderer()

    def text_w(s, family, size, weight="normal", style="normal"):
        t = fig.text(0, 0, s, fontfamily=family, fontsize=size, fontweight=weight, fontstyle=style)
        w = t.get_window_extent(renderer).width
        t.remove()
        return w / fig.dpi * 2.54

    # --- repères ---
    def make_entry(lm, refine, osm=()):
        lat, lon, alt = lm.lat, lm.lon, float(lm.alt_m)
        status, radius, alt_ref = "", P["geo_snap_radius_m"], alt
        if refine and osm and lm.tier in ("primary", "secondary"):
            hit = osm_resolve(lm, osm)
            if hit:
                _, lat, lon, _, oname, d = hit
                status = f"OSM «{oname}» à {d / 1000:.1f} km de ta coordonnée → {lat:.4f}, {lon:.4f} ; "
                radius, alt_ref = 400, None          # sommet le plus haut près du point OSM
        az, dist = bearing_and_distance(obs_lat, obs_lon, lat, lon)
        if not (az0 - 1.0 <= az <= az1 + 1.0):
            return None
        if refine and lm.tier in ("primary", "secondary") and radius > 0:
            la, lo, el, shift = refine_summit(lat, lon, alt_ref if alt_ref is not None else None or alt, radius) \
                if alt_ref is not None else refine_summit(lat, lon, None, radius)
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
        e = Entry(label, int(lm.alt_m), lm.tier, az, sil_at)
        e.hidden = hidden
        e.name_w = text_w(label, fam[st["fam"]], st["size"], st["weight"], st["style"])
        e.alt_w = text_w(fmt_alt(lm.alt_m), sans, st["alt_size"]) if lm.tier != "ski" else 0.0
        e.line_h = st["size"] * 1.25 / 72 * 2.54
        return e


    landmarks = [replace(lm, name=RENAME.get(lm.name, lm.name)) for lm in LANDMARKS] + EXTRA_LANDMARKS
    entries: list[Entry] = []
    places: list[tuple[float, str, float]] = []
    for lm in landmarks:
        if lm.tier == "place":
            az, dist = bearing_and_distance(obs_lat, obs_lon, lm.lat, lm.lon)
            if az0 <= az <= az1:
                places.append((az, lm.name, dist / 1000.0))
            continue
        if lm.tier == "secondary" and not P["show_secondary"]:
            continue
        e = make_entry(lm, True, osm)
        if e:
            entries.append(e)
    n_manual = len(entries)

    # --- comblement des trous : crêtes visibles sans repère ---
    print(f"Crêtes candidates (trous > {P['fill_gap_deg']}°) — OSM : {len(osm)} sommets nommés chargés")
    taken = [e.az for e in entries]
    taken_u: list[float] = []
    unnamed = []
    n_auto = 0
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
        print("  Crêtes à nommer (fichier OSM absent ou sans correspondance) :")
        for az, dk, el, la, lo in sorted(unnamed)[:30]:
            print(f"    az={az:7.2f}°  d={dk:5.1f} km  alt≈{el:5.0f} m  lat={la:.4f} lon={lo:.4f}")
    entries.sort(key=lambda e: e.az)
    print(f"{len(entries)} étiquettes ({n_manual} manuelles, {n_auto} automatiques)")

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

    # --- ciel ---
    ny_s, nx_s = 256, 400
    ys_s = np.linspace(y_top, y_bot, ny_s)
    tt = np.linspace(0, 1, ny_s)[:, None, None]
    s1 = lerp(C["sky_top"], C["sky_mid"], np.clip(tt / 0.55, 0, 1) ** 1.2)
    s2 = lerp(C["sky_mid"], C["sky_horizon"], np.clip((tt - 0.55) / 0.45, 0, 1) ** 1.5)
    base = np.where(tt < 0.55, s1, s2)
    gx = np.exp(-0.5 * ((np.linspace(az0, az1, nx_s) - P["glow_az"]) / P["glow_width_deg"]) ** 2)[None, :, None]
    gy = np.exp(-np.clip(ys_s, 0, None) / P["glow_height_deg"])[:, None, None]
    g = P["glow_strength"] * gx * gy
    sky = base * (1 - g) + np.array(to_rgb(C["glow"])) * g
    ax.imshow(sky, extent=(az0, az1, y_bot, y_top), aspect="auto", origin="upper", zorder=0)


    # --- strates, du lointain au proche ---
    nx, ny = 400, 64
    xs_img = np.linspace(az0, az1, nx)
    ys_img = np.linspace(y_top, y_bot, ny)
    L = P["haze_length_km"] * 1000.0
    for rank, idx in enumerate(reversed(range(len(layers)))):
        crest = layers[idx]
        tfar = 1.0 - math.exp(-reps[idx] / L)
        col = lerp(C["near"], C["haze"], tfar ** 0.9)
        z = 10 + rank * 2
        c_img = np.interp(xs_img, az_f, crest)
        depth_cm = (c_img[None, :] - ys_img[:, None]) * s
        k = np.clip(depth_cm / P["mist_depth_cm"], 0, 1) ** 1.3 * P["mist_strength"] * (0.35 + 0.65 * tfar)
        img = col[None, None, :] * (1 - k[..., None]) + lerp(col, C["haze"], 1.0)[None, None, :] * k[..., None]
        dx = xs_img[1] - xs_img[0]
        slope = np.gradient(smooth(c_img, 2.0), dx)
        lit = np.clip(slope * (s / xcm) / 1.5, -1.0, 1.0)          # >0 : versant tourné vers la lumière
        amt = (P["relief_light"] * (1 - 0.6 * tfar) * np.abs(lit)[None, :]
            * np.exp(-np.clip(depth_cm, 0, None) / 1.4))
        tgt = np.where(lit[None, :, None] > 0, np.array(to_rgb(C["light"])), np.array(to_rgb(C["shade"])))
        img = img * (1 - amt[..., None]) + tgt * amt[..., None]
        im = ax.imshow(img, extent=(az0, az1, y_bot, y_top), aspect="auto", origin="upper",
                       interpolation="bilinear", zorder=z)
        poly = Polygon(np.column_stack([np.r_[az_f, az_f[-1], az_f[0]], np.r_[crest, y_bot - 5, y_bot - 5]]),
                       closed=True, transform=ax.transData)
        im.set_clip_path(poly)
        ax.plot(az_f, crest, color=lerp(col, (1, 1, 1), 0.35), lw=0.45 + 0.35 * (1 - tfar),
                alpha=0.75, zorder=z + 1, solid_capstyle="round")
        if tfar < 0.55:
            for j in range(1, P["echo_n"] + 1):
                ax.plot(az_f, crest - j * P["echo_gap_cm"] / s, color=lerp(col, C["ink"], 0.25), lw=0.22,
                        alpha=0.30 * (1 - j / (P["echo_n"] + 1)), zorder=z + 0.5)

    # --- bande sol ---
    ax.add_patch(Rectangle((az0, y_bot), az1 - az0, strip_cm / s, fc=C["ground"], ec="none", zorder=50))
    ax.plot([az0, az1], [to_y(strip_cm)] * 2, color=C["cream"], lw=0.4, alpha=0.35, zorder=51)

    # --- étiquettes en éventail : base commune, écartement minimal par régression isotone ---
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
            ax.plot([e.az, e.az, xl_deg], [e.anchor, to_y(y_e), to_y(y_b - 0.05)], color=color,
                    lw=st["stem_lw"], alpha=0.8, zorder=60, solid_capstyle="butt", solid_joinstyle="round")
            if e.kind in ("ski", "site"):
                ax.plot(e.az, e.anchor, marker="D" if e.kind == "ski" else "^", ms=2.6, color=color, zorder=61)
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
                    [yb - 0.12 / s, yb, yb, yb - 0.12 / s], color=C["sector"], lw=0.5, alpha=0.8, zorder=40)
            ax.text(mid, yb + 0.12 / s, spaced(sec.name), ha="center", va="bottom", fontfamily=serif,
                    fontsize=8.2, fontweight="semibold", color=C["sector"], zorder=62, clip_on=False)
        else:
            yb = to_y(0.95)
            ax.plot([sec.az_min, sec.az_min, sec.az_max, sec.az_max],
                    [yb + 0.1 / s, yb, yb, yb + 0.1 / s], color=C["sector_bottom"], lw=0.5, alpha=0.8, zorder=52)
            ax.text(mid, to_y(0.35), spaced(sec.name), ha="center", va="bottom", fontfamily=serif,
                    fontsize=7.2, color=C["sector_bottom"], zorder=62)

    # --- villes en contrebas ---
    rows_right = [-1e9] * 3
    for az, name, dist_km in sorted(places):
        x = (az - az0) * xcm
        label = f"{name}  ·  {dist_km:.0f} km"
        w = text_w(label, sans, 6.8)
        row = next((i for i, r in enumerate(rows_right) if x - w / 2 > r + 0.3), 0)
        rows_right[row] = x + w / 2
        ax.plot(az, to_y(strip_cm), marker="^", ms=3.0, color=C["cream"], zorder=55, clip_on=False)
        ax.text(az, to_y(strip_cm - 0.28 - row * 0.5), label, ha="center", va="top", fontfamily=sans,
                fontsize=6.8, color=C["cream"], zorder=62)

    # --- axes, titre, cadre ---
    ax.set_xlim(az0, az1)
    ax.set_ylim(y_bot, y_top)
    ax.set_xticks(range(int(math.ceil(az0 / 10) * 10), int(az1) + 1, 10))
    ax.set_xticklabels([f"{v}°" + (" S" if v == 180 else "") for v in ax.get_xticks()],
                       fontfamily=sans, fontsize=7, color=C["ink2"])
    ax.set_xticks(np.arange(az0, az1 + 0.1, 2.5), minor=True)
    ax.tick_params(axis="x", which="major", length=4, color=C["ink2"], pad=4)
    ax.tick_params(axis="x", which="minor", length=2, color=C["ink2"])
    ax.set_yticks([])
    for sp in ("top", "right", "left"):
        ax.spines[sp].set_visible(False)
    ax.spines["bottom"].set_color(C["ink2"])
    ax.spines["bottom"].set_linewidth(0.6)

    fig.text(mg["left"] / W, 1.85 / H, spaced(P["title"]), fontfamily=serif, fontsize=21,
             fontweight="semibold", color=C["ink"], ha="left", va="baseline")
    fig.text(mg["left"] / W, 1.05 / H,
             f"Vue depuis {P['place_name']}  ·  {dms(obs_lat, 'N', 'S')}  ·  {dms(obs_lon, 'E', 'O')}  ·  altitude {obs_alt:.0f} m",
             fontfamily=sans, fontsize=8, color=C["ink2"], ha="left", va="baseline")
    fig.text(1 - mg["right"] / W, 1.05 / H,
             f"Azimuts {az0:.1f}°–{az1:.1f}°  ·  échelle verticale exagérée ×{E:.1f}  ·  données {P['data_credit']}",
             fontfamily=sans, fontsize=7, color=C["ink2"], ha="right", va="baseline")
    fig.add_artist(Rectangle((0.5 / W, 0.5 / H), 1 - 1.0 / W, 1 - 1.0 / H, transform=fig.transFigure,
                             fill=False, ec=C["ink"], lw=0.6))

    # --- export ---
    base = P["output_base"]
    for ext in ("svg", "pdf"):
        fig.savefig(f"{base}.{ext}", dpi=CONFIG["dpi"], facecolor=fig.get_facecolor())
        print(f"Enregistré : {base}.{ext}")
    if P["grain"]:
        add_grain(fig)
    fig.savefig(f"{base}.png", dpi=CONFIG["dpi"], facecolor=fig.get_facecolor())
    print(f"Enregistré : {base}.png")
    plt.close(fig)

if __name__ == "__main__":
    render()
