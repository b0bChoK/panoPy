from __future__ import annotations

import difflib
import math
from dataclasses import dataclass

import matplotlib.pyplot as plt
import numpy as np
from scipy.interpolate import PchipInterpolator

from .config import Project
from .geometry import Geometry
from .drawing import pick_font, smooth, fmt_alt, fmt_km
from .osm import _key, _same_key, load_osm, load_peaks, parse_num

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


def measure_entry(entry: Entry, params: dict, style: dict, families: dict, text_width) -> Entry:
    scale = params["font_scale"]
    entry.name_w = text_width(entry.name, families[style["fam"]], style["size"] * scale,
                              style["weight"], style["style"])
    entry.alt_w = text_width(entry.sub, families["sans"], style["alt_size"] * scale) if entry.sub else 0.0
    entry.line_h = style["size"] * scale * 1.25 / 72 * 2.54
    entry.len_cm = entry.name_w + (params["label_name_alt_gap_cm"] + entry.alt_w if entry.alt_w else 0.0)
    return entry

def discover_rows(project: Project, geo: Geometry) -> list[dict]:
    OBS = project.observer.model_dump()
    P = dict(near_file=str(project.data.near_file))
    near = load_osm(P["near_file"])
    if not near:
        raise ValueError(f"{P['near_file']} ne contient aucun repere OSM")
    az0, az1 = OBS["az_start"], OBS["az_end"]
    rows = []
    for e in near:
        t = e["tags"]
        is_water = t.get("man_made") in ("water_tower", "storage_tank") or "water" in t.get("tower:type", "")
        is_church = t.get("building") in ("church", "chapel") or t.get("amenity") == "place_of_worship"
        if not (is_water or is_church):
            continue
        az, d = geo.bearing_and_distance(e["lat"], e["lon"])
        if az0 <= az <= az1 and d <= 15_000:
            rows.append((az, d, e, "château d'eau" if is_water else "église/chapelle"))
    if not rows:
        return []
    grounds = geo.terrain.elevations([(e["lat"], e["lon"]) for _, _, e, _ in rows])
    return [dict(osm_id=e["key"], kind=kind, name=e["tags"].get("name", "(sans nom)"),
                 lat=e["lat"], lon=e["lon"], az_deg=az, distance_m=d, ground_m=float(g),
                 angle_deg=geo.elevation_angle_deg(g, d))
            for (az, d, e, kind), g in sorted(zip(rows, grounds), key=lambda x: x[0][0])]


def discover(project: Project, geo: Geometry):
    rows = discover_rows(project, geo)
    if not rows:
        print("Rien trouvé dans le champ de vue (< 15 km).")
        return
    print(f"{'osm_id':16s} {'type':16s} {'nom':36s} {'az':>7s} {'dist':>7s} {'sol':>6s} {'angle (sol)':>11s}")
    for e in rows:
        print(f"{e['osm_id']:16s} {e['kind']:16s} {e['name'][:36]:36s} "
              f"{e['az_deg']:6.1f}° {e['distance_m'] / 1000:5.1f}km {e['ground_m']:5.0f}m {e['angle_deg']:10.2f}°")
    print("\nCopier l'osm_id voulu dans landmarks.yaml, section near.")

def prepare_terrain(project: Project, P, geo: Geometry):
    OBS = project.observer.model_dump()
    az0, az1 = OBS["az_start"], OBS["az_end"]
    azs, ds, ang, elev = geo.compute_angle_matrix()
    az_f = np.linspace(az0, az1, (len(azs) - 1) * P["upsample"] + 1)
    sigma = P["smooth_deg"] / OBS["az_step"]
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
    return dict(az_f=az_f, sil=sil, y_min=y_min, layers=layers, reps=reps, spans=spans), (azs, ds, ang, elev)


def prepare(project: Project, P, geo: Geometry):
    OBS = project.observer.model_dump()
    STYLE = {k: v.model_dump() for k, v in project.typography.labels.items()}
    PEAKS = project.landmarks.peaks
    FIXED = project.landmarks.fixed
    NEAR_POIS = project.landmarks.near
    NUDGE_DEG = project.landmarks.nudge_deg
    serif, sans = pick_font(P["serif"]), pick_font(P["sans"])
    fam = {"serif": serif, "sans": sans}
    fs = P["font_scale"]
    print(f"Polices : serif={serif}, sans={sans}")
    plt.rcParams["svg.fonttype"] = "path"
    plt.rcParams["pdf.fonttype"] = 42

    az0, az1 = OBS["az_start"], OBS["az_end"]
    terrain_data, (azs, ds, ang, elev) = prepare_terrain(project, P, geo)
    az_f, sil, y_min = (terrain_data[k] for k in ("az_f", "sil", "y_min"))
    layers, reps, spans = (terrain_data[k] for k in ("layers", "reps", "spans"))
    landmark_details = []

    def detail(key, name, lat, lon, altitude, az, distance, hidden=None, osm_id=None):
        landmark_details.append(dict(key=key, name=name, lat=lat, lon=lon, altitude=altitude,
                                     azimuth=az, distance_m=distance, hidden=hidden, osm_id=osm_id))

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
        a = geo.elevation_angle_deg(alt, dist)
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
        label = f"Ski · {name}" if tier == "ski" else name
        e = Entry(label, sub, tier, az, anchor, dist_m=dist, hidden=hidden)
        return measure_entry(e, P, STYLE[tier], fam, text_w)

    peaks_osm = load_peaks(P["peaks_file"])
    print(f"OSM : {len(peaks_osm)} sommets nommés dans {P['peaks_file']}")
    used_keys: set[str] = set()
    entries: list[Entry] = []
    places: list[tuple[float, str, float]] = []

    # --- 1. sommets : résolus par nom dans OSM ---
    for index, selected in enumerate(PEAKS):
        name, tier, hint = selected.name, selected.tier, selected.altitude_hint_m
        if not selected.enabled:
            print(f"    {name:26s} [non affiché : désactivé dans le projet]")
            continue
        if tier == "secondary" and not P["show_secondary"]:
            print(f"    {name:26s} [non affiché : sommets secondaires désactivés]")
            continue
        kn = _key(name)
        cands = []
        pool = peaks_osm
        if selected.lat is not None:
            pool = [dict(key=selected.osm_id or f"coordinates/{selected.lat}/{selected.lon}",
                         name=name, nkey=kn, lat=selected.lat, lon=selected.lon,
                         ele=selected.osm_alt_m if selected.osm_alt_m is not None else float("nan"))]
        for p in pool:
            if selected.osm_id is not None and p["key"] != selected.osm_id:
                continue
            if selected.osm_id is None and not _same_key(kn, p["nkey"]):
                continue
            az, d = geo.bearing_and_distance(p["lat"], p["lon"])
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
        la, lo, el, shift = geo.refine_summit(best["lat"], best["lon"], None, P["peak_snap_radius_m"])
        az, dist = geo.bearing_and_distance(la, lo)
        if not (az0 <= az <= az1):
            print(f"    {name:26s} [non affiché : hors du champ de vue après recalage MNT]")
            continue
        nudge = NUDGE_DEG.get(name, 0.0)
        az_use = az + nudge
        alt_label = best["ele"] if not math.isnan(best["ele"]) else el
        note = f"  ⚠ OSM {alt_label:.0f} m vs indicatif {hint}" if hint and abs(alt_label - hint) > 100 else ""
        hidden = is_hidden(el, dist, az)
        detail(f"peaks:{index}", name, best["lat"], best["lon"], float(alt_label),
               az, dist, hidden, selected.osm_id if selected.lat is not None else best["key"])
        print(f"    {name:26s} az={az:7.2f}° d={dist / 1000:5.1f} km  OSM «{best['name']}» {best['key']} "
              f"ele={alt_label:.0f} ; calé de {shift:3.0f} m (MNT {el:.0f}){note}"
              f"{f'  [décalé de {nudge:+.2f}°]' if nudge else ''}{'  [masqué]' if hidden else ''}")
        if tier == "primary":   # diagnostic : le sommet attendu est-il bien dans la silhouette dessinée ?
            a_exp = geo.elevation_angle_deg(el, dist)
            s_here = float(np.interp(az_use, az_f, sil))
            w = np.abs(az_f - az_use) <= 0.6
            j = int(np.argmax(sil[w]))
            az_pk, s_pk = float(az_f[w][j]), float(sil[w][j])
            warn = "  ⚠ silhouette plus basse que le sommet attendu" if (s_here < a_exp - 0.10 and not hidden) else ""
            print(f"      ↳ attendu {a_exp:+.2f}° · silhouette ici {s_here:+.2f}° · "
                  f"crête voisine la plus haute {s_pk:+.2f}° à {az_pk - az_use:+.2f}°{warn}")
        if drop_hidden(hidden, tier) and not selected.force_display:
            print(f"      ↳ étiquette retirée : masquée par le relief, politique {P['hidden_policy']}")
            continue
        if hidden:
            reason = "affichage forcé" if selected.force_display else f"politique {P['hidden_policy']}"
            print(f"      ↳ étiquette conservée en pointillés : {reason}")
        used_keys.add(best["key"])
        entries.append(new_entry(name, tier, az_use, anchor_at(az_use, dist), fmt_alt(alt_label), hidden, dist))

    # --- 2. repères fixes (stations, site, villes) ---
    for index, point in enumerate(FIXED):
        if not point.enabled:
            print(f"    {point.name:26s} [non affiché : désactivé dans le projet]")
            continue
        name, lat, lon, alt, tier = point.name, point.lat, point.lon, point.alt_m, point.tier
        az, dist = geo.bearing_and_distance(lat, lon)
        detail(f"fixed:{index}", name, lat, lon, alt, az, dist, is_hidden(alt, dist, az))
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
    for index, point in enumerate(NEAR_POIS):
        if not point.enabled:
            print(f"    {point.name:26s} [non affiché : désactivé dans le projet]")
            continue
        poi = point.model_dump(exclude_none=True)
        h = float(poi.get("h_m", 0.0))
        if poi.get("lat") is not None:
            lat, lon, osm_h = poi["lat"], poi["lon"], float("nan")
        elif poi.get("osm_id") in near_osm:
            e = near_osm[poi["osm_id"]]
            lat, lon, osm_h = e["lat"], e["lon"], parse_num(e["tags"].get("height", ""))
        else:
            print(f"    {poi['name']:26s} ✗ ignoré : osm_id absent de {P['near_file']} (voir --discover)")
            continue
        az, dist = geo.bearing_and_distance(lat, lon)
        ground = float(geo.terrain.elevations([(lat, lon)])[0])
        a_true = geo.elevation_angle_deg(ground + h, dist)
        detail(f"near:{index}", poi["name"], lat, lon, ground + h, az, dist,
               is_hidden(ground + h, dist, az), poi.get("osm_id"))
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
            print(f"      ↳ étiquette non affichée : hors du champ de vue")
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
    for c in sorted(geo.crest_candidates(P, azs, ds, ang, elev, az_f, sil), key=lambda c: -c["alt"]):
        if n_auto >= P["max_auto"]:
            break
        if min((abs(c["az"] - a) for a in taken), default=999.0) < P["fill_gap_deg"]:
            continue
        la, lo, el, _ = geo.refine_summit(c["lat"], c["lon"], None, 800.0)
        k, cs = 111_320.0, math.cos(math.radians(la))
        best, best_sc = None, 1e9
        for p in peaks_osm:
            dd = math.hypot((p["lat"] - la) * k, (p["lon"] - lo) * k * cs)
            if dd > 1200.0 or p["key"] in used_keys:
                continue
            if any(_same_key(_key(name), p["nkey"]) for name in project.landmarks.excluded_peaks):
                continue
            if any(not psel.enabled and _same_key(_key(psel.name), p["nkey"]) for psel in PEAKS):
                continue
            if not math.isnan(p["ele"]) and abs(p["ele"] - el) > 80:
                continue
            sc = dd + (0.0 if math.isnan(p["ele"]) else abs(p["ele"] - el))
            if sc < best_sc:
                best, best_sc = p, sc
        if best:
            az, dist = geo.bearing_and_distance(la, lo)
            if not (az0 <= az <= az1):
                continue
            alt_label = best["ele"] if not math.isnan(best["ele"]) else el
            hidden = is_hidden(el, dist, az)
            print(f"    auto : {best['name']:26s} az={az:7.2f}° d={dist / 1000:5.1f} km ele={alt_label:.0f}")
            if drop_hidden(hidden, "auto"):
                print(f"      ↳ étiquette automatique retirée : masquée par le relief, politique {P['hidden_policy']}")
                continue
            if hidden:
                print(f"      ↳ étiquette automatique conservée en pointillés : politique {P['hidden_policy']}")
            used_keys.add(best["key"])
            detail(f"auto:{best['key']}", best["name"], best["lat"], best["lon"],
                   float(alt_label), az, dist, hidden, best["key"])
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
                spans=spans, entries=entries, places=places, accent_az=accent_az,
                landmark_details=landmark_details)
