from __future__ import annotations

import math
import time
from datetime import datetime
from pathlib import Path

import numpy as np
from matplotlib import font_manager
from matplotlib.colors import to_rgb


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
