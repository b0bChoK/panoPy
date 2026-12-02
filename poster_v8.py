# poster_v8.py — Poster "strates atmosphériques" (piste A)
# Réutilise CONFIG, LANDMARKS, SECTOR_BANDS et le cache MNT de panorama_pyrennees.py
from __future__ import annotations

import math
from dataclasses import dataclass, replace

import matplotlib

from dem_local import fetch_elevations_local
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager
from matplotlib.colors import to_rgb
from matplotlib.patches import Polygon, Rectangle

try:
    from scipy.interpolate import PchipInterpolator
except ImportError:  # repli : interpolation linéaire
    PchipInterpolator = None

from panorama_pyrennees import (
    CONFIG, LANDMARKS, SECTOR_BANDS, Landmark,
    bearing_and_distance, destination_point,
)

from dem_robust import fetch_elevations_robust, DemDownloadInterrupted

# ==============================================================================
# PARAMÈTRES DU POSTER
# ==============================================================================
POSTER = {
    "poster_cm": (60.0, 20.0),                     # (largeur, hauteur) -> (60, 30) pour du 30x60
    "margins_cm": dict(left=1.6, right=1.6, bottom=3.4, top=1.0),
    "strip_cm": 2.6,                               # hauteur de la bande "sol"
    "sector_headroom_cm": 1.5,                     # place réservée aux massifs, en haut
    "exaggeration": None,                          # None = automatique ; sinon ex. 3.5
    "exaggeration_max": 6.0,
    "valley_pad_deg": 0.15,

    # Strates : bornes de distance en km (du proche au lointain)
    "layer_edges_km": [0, 6, 12, 20, 30, 42, 55, 70, 85, 100, 118, 140, 165],
    "smooth_sigma": 0.7,                           # lissage en nombre d'échantillons d'azimut
    "upsample": 5,
    "haze_length_km": 75.0,                        # distance caractéristique de la brume
    "mist_depth_cm": 1.8,
    "mist_strength": 0.55,

    # Étiquettes
    "label_gap_cm": 0.18,
    "label_name_alt_gap_cm": 0.14,
    "snap_to_crest_deg": 0.4,
    "show_secondary": True,

    "colors": dict(
        paper="#FBF9F5", sky_top="#F8F5EE", sky_horizon="#E6ECF2", haze="#DCE5EE",
        near="#25323F", ground="#18222B", ink="#17212B", ink2="#5E6B78",
        ski="#1E6B7B", site="#9A4B2F", cream="#EDE8DC", sector="#1E6B7B",
        sector_bottom="#9FB3C3",
    ),
    "serif": ["Cormorant Garamond", "EB Garamond", "Playfair Display", "Libre Baskerville", "Georgia", "DejaVu Serif"],
    "sans": ["Lato", "Source Sans 3", "Helvetica Neue", "Arial", "DejaVu Sans"],

    "title": "LES PYRÉNÉES",
    "place_name": "Cintegabelle",
    "output_base": "pyrenees_poster_A_20x60",
}

# Lieux ajoutés (coordonnées à vérifier sur OSM/IGN).
# "site"  = repère visible sur la crête ; "place" = ville en contrebas, dans la bande sol.
EXTRA_LANDMARKS = [
    Landmark("Château de Montségur", 42.8740, 1.8330, 1216, "site"),
    Landmark("Foix", 42.9650, 1.6054, 400, "place"),
    Landmark("Le Mas-d'Azil", 43.0786, 1.3617, 290, "place"),
    Landmark("Saint-Girons", 42.9855, 1.1455, 400, "place"),
]
RENAME = {"Ax les Thermes": "Ax 3 Domaines"}

# Style des étiquettes par type
STYLE = {
    "primary":   dict(fam="serif", size=8.2, weight="semibold", style="normal", color="ink",  alt_size=6.6, stem_lw=0.55),
    "secondary": dict(fam="serif", size=6.6, weight="normal",   style="italic", color="ink2", alt_size=5.6, stem_lw=0.40),
    "ski":       dict(fam="sans",  size=6.8, weight="semibold", style="normal", color="ski",  alt_size=5.8, stem_lw=0.50),
    "site":      dict(fam="serif", size=7.6, weight="semibold", style="italic", color="site", alt_size=6.2, stem_lw=0.50),
}
PRIORITY = {"primary": 3000, "site": 2500, "ski": 2000, "secondary": 0}


# ==============================================================================
# OUTILS
# ==============================================================================
def pick_font(candidates: list[str]) -> str:
    names = {f.name for f in font_manager.fontManager.ttflist}
    for c in candidates:
        if c in names:
            return c
    return candidates[-1]


def lerp(c1, c2, t):
    c1, c2 = np.array(to_rgb(c1) if isinstance(c1, str) else c1), np.array(to_rgb(c2) if isinstance(c2, str) else c2)
    return c1 * (1 - t) + c2 * t


def smooth(profile: np.ndarray, sigma: float) -> np.ndarray:
    if sigma <= 0:
        return profile
    r = int(3 * sigma) + 1
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    return np.convolve(np.pad(profile, r, mode="edge"), k, mode="valid")


def upsample(x, y, x_fine):
    return PchipInterpolator(x, y)(x_fine) if PchipInterpolator else np.interp(x_fine, x, y)


def dms(v: float, pos: str, neg: str) -> str:
    h = pos if v >= 0 else neg
    v = abs(v)
    d = int(v)
    m = int((v - d) * 60)
    s = int(round(((v - d) * 60 - m) * 60))
    return f"{d}°{m:02d}′{s:02d}″ {h}"


def spaced(text: str) -> str:
    return "   ".join(" ".join(w) for w in text.split(" "))


def fmt_alt(alt: float) -> str:
    return f"{int(alt):,}".replace(",", "\u00a0") + "\u00a0m"


def overlap(a, b) -> bool:
    return a[0] < b[1] and b[0] < a[1] and a[2] < b[3] and b[2] < a[3]


@dataclass
class Entry:
    name: str
    alt: int
    kind: str
    az: float
    anchor: float
    prio: float
    name_w: float = 0.0
    alt_w: float = 0.0
    line_h: float = 0.0

    @property
    def len_cm(self) -> float:
        return self.name_w + (POSTER["label_name_alt_gap_cm"] + self.alt_w if self.alt_w else 0.0)


# ==============================================================================
# DONNÉES : matrice d'angles (azimut x distance), réutilise le cache MNT
# ==============================================================================
def compute_angle_matrix():
    az0, az1, step = CONFIG["az_start_deg"], CONFIG["az_end_deg"], CONFIG["az_step_deg"]
    azs = np.arange(az0, az1 + step / 2, step)
    ds = np.arange(CONFIG["dist_step_m"], CONFIG["max_dist_m"] + CONFIG["dist_step_m"] / 2, CONFIG["dist_step_m"])
    pts = [destination_point(CONFIG["obs_lat"], CONFIG["obs_lon"], float(a), float(d)) for a in azs for d in ds]
    elev = np.array(fetch_elevations_local(pts), dtype=float).reshape(len(azs), len(ds))
    drop = (1.0 - CONFIG["refraction_k"]) * ds**2 / (2.0 * CONFIG["earth_radius_m"])
    ang = np.degrees(np.arctan2(elev - drop[None, :] - CONFIG["obs_alt_m"], ds[None, :]))
    return azs, ds, ang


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

    az0, az1 = CONFIG["az_start_deg"], CONFIG["az_end_deg"]
    azs, ds, ang = compute_angle_matrix()
    az_f = np.linspace(az0, az1, (len(azs) - 1) * P["upsample"] + 1)

    # --- strates (du proche au lointain) ---
    edges = np.array(P["layer_edges_km"], dtype=float) * 1000.0
    layers, reps = [], []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (ds > lo) & (ds <= hi)
        if m.any():
            prof = smooth(ang[:, m].max(axis=1), P["smooth_sigma"])
            layers.append(upsample(azs, prof, az_f))
            reps.append(0.5 * (lo + hi))
    sil = np.max(layers, axis=0)  # silhouette visible

    # --- géométrie de la page ---
    W, H = P["poster_cm"]
    mg = P["margins_cm"]
    ax_w, ax_h = W - mg["left"] - mg["right"], H - mg["bottom"] - mg["top"]
    xcm = ax_w / (az1 - az0)  # cm par degré d'azimut
    fig = plt.figure(figsize=(W / 2.54, H / 2.54), dpi=CONFIG["dpi"], facecolor=C["paper"])
    ax = fig.add_axes([mg["left"] / W, mg["bottom"] / H, ax_w / W, ax_h / H])
    renderer = fig.canvas.get_renderer()

    def text_w(s, family, size, weight="normal", style="normal") -> float:
        t = fig.text(0, 0, s, fontfamily=family, fontsize=size, fontweight=weight, fontstyle=style)
        w = t.get_window_extent(renderer).width
        t.remove()
        return w / fig.dpi * 2.54

    # --- repères ---
    landmarks = [replace(lm, name=RENAME.get(lm.name, lm.name)) for lm in LANDMARKS] + EXTRA_LANDMARKS
    entries: list[Entry] = []
    places: list[tuple[float, str, float]] = []
    snap = P["snap_to_crest_deg"]
    for lm in landmarks:
        az, dist = bearing_and_distance(CONFIG["obs_lat"], CONFIG["obs_lon"], lm.lat, lm.lon)
        if not (az0 <= az <= az1):
            continue
        if lm.tier == "place":
            places.append((az, lm.name, dist / 1000.0))
            continue
        if lm.tier == "secondary" and not P["show_secondary"]:
            continue
        az_used = az
        if lm.tier in ("primary", "secondary") and snap > 0:
            w = np.abs(az_f - az) <= snap
            j = int(np.argmax(sil[w]))
            az_used = float(az_f[w][j])
            print(f"    {lm.name:26s} az={az:7.2f}° -> crête {az_used:7.2f}° (Δ={az_used - az:+.2f}°)")
        anchor = float(np.interp(az_used, az_f, sil))
        st = STYLE[lm.tier]
        label = f"Ski · {lm.name}" if lm.tier == "ski" else lm.name
        e = Entry(label, lm.alt_m, lm.tier, az_used, anchor, PRIORITY[lm.tier] + lm.alt_m)
        e.name_w = text_w(label, fam[st["fam"]], st["size"], st["weight"], st["style"])
        e.alt_w = text_w(fmt_alt(lm.alt_m), sans, st["alt_size"]) if lm.tier != "ski" else 0.0
        e.line_h = st["size"] * 1.25 / 72 * 2.54
        entries.append(e)

    # --- exagération verticale ---
    y_min = float(sil.min()) - P["valley_pad_deg"]
    sector_cm, strip_cm, gap = P["sector_headroom_cm"], P["strip_cm"], P["label_gap_cm"]
    if P["exaggeration"] is None:
        limits = []
        for e in entries + [None]:
            if e is None:
                base, ln = float(sil.max()), 0.0
            else:
                win = np.abs(az_f - e.az) <= (e.line_h / 2 + 0.15) / xcm
                base, ln = float(sil[win].max()), e.len_cm
            h_deg = base - y_min
            if h_deg > 0:
                limits.append((ax_h - sector_cm - strip_cm - gap - ln) / (h_deg * xcm))
        E = min(P["exaggeration_max"], 0.95 * min(limits))
    else:
        E = P["exaggeration"]
    s = xcm * E  # cm par degré d'élévation
    y_bot = y_min - strip_cm / s
    y_top = y_bot + ax_h / s
    to_cm = lambda y: (y - y_bot) * s
    to_y = lambda c: y_bot + c / s
    print(f"Exagération verticale : ×{E:.2f}")

    # --- ciel ---
    t = np.linspace(0, 1, 256) ** 1.4
    sky = np.array([lerp(C["sky_top"], C["sky_horizon"], v) for v in t]).reshape(256, 1, 3)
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
        im = ax.imshow(img, extent=(az0, az1, y_bot, y_top), aspect="auto", origin="upper",
                       interpolation="bilinear", zorder=z)
        poly = Polygon(np.column_stack([np.r_[az_f, az_f[-1], az_f[0]], np.r_[crest, y_bot - 5, y_bot - 5]]),
                       closed=True, transform=ax.transData)
        im.set_clip_path(poly)
        ax.plot(az_f, crest, color=lerp(col, (1, 1, 1), 0.35), lw=0.45 + 0.35 * (1 - tfar),
                alpha=0.75, zorder=z + 1, solid_capstyle="round")

    # --- bande sol ---
    ax.add_patch(Rectangle((az0, y_bot), az1 - az0, strip_cm / s, fc=C["ground"], ec="none", zorder=50))
    ax.plot([az0, az1], [to_y(strip_cm)] * 2, color=C["cream"], lw=0.4, alpha=0.35, zorder=51)

    # --- placement des étiquettes (en cm) ---
    ceiling = ax_h - sector_cm
    placed = []
    for e in sorted(entries, key=lambda e: -e.prio):
        x = (e.az - az0) * xcm
        hw = e.line_h / 2
        a_cm = to_cm(e.anchor)
        win = np.abs(az_f - e.az) <= (hw + 0.15) / xcm
        y0 = max(to_cm(float(sil[win].max())), a_cm) + gap
        ok = False
        for _ in range(8):
            y1 = y0 + e.len_cm
            if y1 > ceiling:
                break
            tr, sr = (x - hw, x + hw, y0, y1), (x - 0.02, x + 0.02, a_cm, y0)
            shift, bad = None, False
            for q in placed:
                if overlap(sr, q["tr"]):
                    bad = True
                    break
                if overlap(tr, q["tr"]):
                    shift = max(shift or 0.0, q["tr"][3] + gap)
                if overlap(tr, q["sr"]):
                    shift = max(shift or 0.0, q["sr"][3] + gap)
            if bad:
                break
            if shift is None:
                ok = True
                break
            y0 = shift
        if ok:
            placed.append(dict(e=e, y0=y0, tr=(x - hw, x + hw, y0, y0 + e.len_cm), sr=(x - 0.02, x + 0.02, a_cm, y0)))
        else:
            print(f"    [écarté] {e.name} (pas de place)")

    for q in placed:
        e, st = q["e"], STYLE[q["e"].kind]
        color = C[st["color"]]
        ax.plot([e.az, e.az], [e.anchor, to_y(q["y0"] - 0.03)], color=color, lw=st["stem_lw"],
                alpha=0.8, zorder=60, solid_capstyle="butt")
        if e.kind in ("ski", "site"):
            ax.plot(e.az, e.anchor, marker="D" if e.kind == "ski" else "^", ms=2.6, color=color, zorder=61)
        ax.text(e.az, to_y(q["y0"]), e.name, rotation=90, rotation_mode="anchor", ha="left", va="center",
                fontfamily=fam[st["fam"]], fontsize=st["size"], fontweight=st["weight"],
                fontstyle=st["style"], color=color, zorder=62)
        if e.alt_w:
            ax.text(e.az, to_y(q["y0"] + e.name_w + P["label_name_alt_gap_cm"]), fmt_alt(e.alt),
                    rotation=90, rotation_mode="anchor", ha="left", va="center",
                    fontfamily=sans, fontsize=st["alt_size"], color=C["ink2"], zorder=62)

    # --- massifs : crochets en haut (ou dans la bande sol) ---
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

    # --- villes en contrebas (bande sol), sur 3 rangées max ---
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
             f"Vue depuis {P['place_name']}  ·  {dms(CONFIG['obs_lat'], 'N', 'S')}  ·  "
             f"{dms(CONFIG['obs_lon'], 'E', 'O')}  ·  altitude {CONFIG['obs_alt_m']:.0f} m",
             fontfamily=sans, fontsize=8, color=C["ink2"], ha="left", va="baseline")
    fig.text(1 - mg["right"] / W, 1.05 / H,
             f"Azimuts {az0:.1f}°–{az1:.1f}°  ·  échelle verticale exagérée ×{E:.1f}  ·  données SRTM 30 m",
             fontfamily=sans, fontsize=7, color=C["ink2"], ha="right", va="baseline")
    fig.add_artist(Rectangle((0.5 / W, 0.5 / H), 1 - 1.0 / W, 1 - 1.0 / H, transform=fig.transFigure,
                             fill=False, ec=C["ink"], lw=0.6))

    base = P["output_base"]
    for ext in ("svg", "pdf", "png"):
        fig.savefig(f"{base}.{ext}", dpi=CONFIG["dpi"], facecolor=fig.get_facecolor())
        print(f"Enregistré : {base}.{ext}")
    plt.close(fig)


if __name__ == "__main__":
    try:
        render()
    except DemDownloadInterrupted as exc:
        print(f"\n{exc}")
        raise SystemExit(1)