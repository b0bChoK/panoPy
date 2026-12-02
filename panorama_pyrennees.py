import json
import math
import time
from dataclasses import dataclass
from pathlib import Path
import numpy as np
import requests
import matplotlib.pyplot as plt

# ==============================================================================
# CENTRALIZED CONFIGURATION (GEOMETRY, DATA & VISUAL STYLE)
# ==============================================================================
CONFIG = {
    # Observer & framing
    "obs_lat": 43.31943,
    "obs_lon": 1.53543,
    "obs_alt_m": 264.0,
    "az_start_deg": 136.0,
    "az_end_deg": 226.0,
    "az_step_deg": 0.25,
    "max_dist_m": 165_000.0,
    "dist_step_m": 500.0,
    "refraction_k": 0.13,
    "earth_radius_m": 6_371_000.0,
    "vertical_exaggeration": 1.15,
    # "peakfinder_curated": render all landmarks from PeakFinder captures in FOV
    # "strict_los": filter strictly by line-of-sight visibility tolerance
    "label_mode": "peakfinder_curated",
    "visibility_tolerance_deg": 1.50,
    "show_secondary_labels": True,

    # Output format (60 cm x 20 cm -> 3:1)
    "figsize_inches": (23.62, 7.87),
    "dpi": 300,
    "output_svg": "pyrenees_wireframe_3x1_v7.svg",
    "output_pdf": "pyrenees_wireframe_3x1_v7.pdf",
    "export_pdf": True,
    "cache_path": Path("dem_cache_cintegabelle_v3.json"),

    # Typography & titles
    "title_text": "PYRÉNÉES — PROFIL FIL DE FER DEPUIS CINTEGABELLE",
    "subtitle_text": "43.3194°N, 1.5354°E · Alt. {alt:.0f} m · Azimuts {az_start:.1f}°–{az_end:.1f}°",
    "title_fontsize": 12,
    "subtitle_fontsize": 8.5,
    "primary_label_fontsize": 7.5,
    "secondary_label_fontsize": 6.2,
    "ski_label_fontsize": 6.8,
    "sector_label_fontsize": 7.8,
    "label_rotation_deg": 35,
    "min_az_gap_deg": 2.2,
    "num_label_tiers": 8,
    "tier_step_y": 0.42,

    # Palette (solid lines only, front-to-back occlusion)
    "bg_color": "#FBF9F5",
    "foreground_mask_color": "#FBF9F5",
    "ink_primary": "#141C22",
    "ink_secondary": "#64707D",
    "ski_color": "#1E6B7B",
    "sector_label_color": "#1E6B7B",
    "sector_band_color": "#DCE5EE",
    "sector_band_alpha": 0.22,

    # Intermediate wireframe bands (far -> near) using solid lines only
    # Each tuple: (d_min_m, d_max_m, color, linewidth, alpha)
    "distance_bands": [
        (135_000.0, 165_000.0, "#C7D0D9", 0.65, 0.80),
        (110_000.0, 135_000.0, "#AAB5C0", 0.75, 0.85),
        (88_000.0,  110_000.0, "#8D99A6", 0.90, 0.90),
        (68_000.0,  88_000.0,  "#717E8C", 1.05, 0.95),
        (48_000.0,  68_000.0,  "#556270", 1.20, 0.98),
        (30_000.0,  48_000.0,  "#3B4754", 1.35, 1.00),
        (15_000.0,  30_000.0,  "#242E38", 1.55, 1.00),
        (0.0,       15_000.0,  "#141C22", 1.80, 1.00),
    ],
}


@dataclass
class Landmark:
    name: str
    lat: float
    lon: float
    alt_m: float
    tier: str = "primary"  # "primary", "secondary", or "ski"


@dataclass
class SectorBand:
    name: str
    az_min: float
    az_max: float
    y_pos: str = "top"  # "top" or "bottom"


LANDMARKS = [
    # Major peaks from PeakFinder captures
    Landmark("Pic de Soularac", 42.8742, 1.7336, 2368, "primary"),
    Landmark("Mont Fourcat", 42.8936, 1.6622, 2001, "primary"),
    Landmark("Puig de la Grava", 42.6049, 1.9334, 2671, "primary"),
    Landmark("Mirabail", 42.6350, 1.7300, 2617, "primary"),
    Landmark("Pic de Mil Menut", 42.6150, 1.6950, 2778, "primary"),
    Landmark("Tosa de Siscaro", 42.6050, 1.5950, 2818, "primary"),
    Landmark("Pic de l'Estanyo", 42.5930, 1.5680, 2915, "primary"),
    Landmark("Pic de la Font Blanca", 42.6140, 1.4480, 2903, "primary"),
    Landmark("Pica d'Estats", 42.6672, 1.3964, 3143, "primary"),
    Landmark("Pic de Certascan", 42.7040, 1.3030, 2853, "primary"),
    Landmark("Pic de Montareing", 42.7200, 1.2166, 2661, "primary"),
    Landmark("Mont-Roig", 42.6650, 1.2400, 2864, "primary"),
    Landmark("Tuc de Bonabe", 42.7450, 1.0750, 2720, "primary"),
    Landmark("Tuc de Barlonguera", 42.7850, 1.0150, 2802, "primary"),
    Landmark("Pic de Mauberme", 42.7710, 0.9160, 2881, "primary"),
    Landmark("Pic du Canigó", 42.5189, 2.4568, 2784, "primary"),
    Landmark("Mont Valier", 42.7956, 1.0944, 2838, "primary"),
    Landmark("Aneto", 42.6313, 0.6559, 3404, "primary"),

    # Minor / secondary peaks from PeakFinder captures
    Landmark("Cap de la Mounjo", 42.8456, 2.0125, 831, "secondary"),
    Landmark("Sarrat de Rouquieres", 42.8410, 1.9230, 1630, "secondary"),
    Landmark("La Frau", 42.7900, 1.8800, 1925, "secondary"),
    Landmark("Pic de l'Aspre", 42.8550, 1.7700, 1011, "secondary"),
    Landmark("Roc Negre", 42.8650, 1.7100, 969, "secondary"),
    Landmark("Rochers de la Mirouge", 42.8107, 1.6694, 1542, "secondary"),
    Landmark("Prat Moll", 42.6100, 1.6400, 1999, "secondary"),
    Landmark("Pic Oest de Casamanya", 42.5880, 1.5920, 2746, "secondary"),
    Landmark("Rocher de Batail", 42.8350, 1.4950, 1715, "secondary"),
    Landmark("Pic de Pioulou", 42.7950, 1.4750, 2166, "secondary"),
    Landmark("Cap de la Dosse", 42.8100, 1.4550, 1948, "secondary"),
    Landmark("Pic Près de Puntussan", 42.6450, 1.3650, 2702, "secondary"),
    Landmark("Pic de Seron", 42.6850, 1.3350, 2489, "secondary"),
    Landmark("Tuc de Marterat", 42.6850, 1.2850, 2666, "secondary"),
    Landmark("Pic del Port de Tavascan", 42.7200, 1.2500, 2491, "secondary"),
    Landmark("Pic du Portanech", 42.6500, 1.2250, 2559, "secondary"),
    Landmark("Pic de Bassibie", 42.6250, 1.1950, 2543, "secondary"),
    Landmark("Pic de Fonta", 42.7650, 1.1450, 1934, "secondary"),
    Landmark("Pic d'Echeil", 42.8450, 1.1250, 875, "secondary"),
    Landmark("Cap de Bouirech", 42.8150, 1.0950, 1874, "secondary"),
    Landmark("Cabaneres", 42.8650, 1.0350, 753, "secondary"),
    Landmark("Pic de Serre-Haute", 42.7650, 0.9650, 2714, "secondary"),
    Landmark("Pic de Serau", 42.8250, 0.9450, 1720, "secondary"),

    # Candidate ski resorts
    Landmark("Ax les Thermes", 42.7017, 1.8386, 1400, "ski"),
    Landmark("Les Monts d'Olmes", 42.8317, 1.7433, 1450, "ski"),
    Landmark("Guzet", 42.7850, 1.2980, 1500, "ski"),
]


SECTOR_BANDS = [
    SectorBand("PAYS DE SAULT", 150.0, 156.5, "top"),
    SectorBand("MASSIF DE TABE", 157.0, 164.0, "top"),
    SectorBand("VALLÉE DE L'ARIÈGE", 168.0, 175.0, "bottom"),
    SectorBand("ANDORRE", 176.5, 182.5, "top"),
    SectorBand("HAUT-COUSERANS", 188.0, 199.0, "top"),
    SectorBand("MASSIF DU VALIER", 206.0, 217.0, "top"),
    SectorBand("VAL D'ARAN", 218.5, 224.0, "top"),
    SectorBand("CANIGÓ", 137.5, 142.5, "top"),
]


def log_step(step_num: int, total_steps: int, message: str) -> None:
    print(f"[{step_num}/{total_steps}] {message}", flush=True)


def destination_point(lat_deg: float, lon_deg: float, bearing_deg: float, dist_m: float) -> tuple[float, float]:
    r_earth = CONFIG["earth_radius_m"]
    lat1 = math.radians(lat_deg)
    lon1 = math.radians(lon_deg)
    brng = math.radians(bearing_deg)
    ang_dist = dist_m / r_earth

    lat2 = math.asin(
        math.sin(lat1) * math.cos(ang_dist)
        + math.cos(lat1) * math.sin(ang_dist) * math.cos(brng)
    )
    lon2 = lon1 + math.atan2(
        math.sin(brng) * math.sin(ang_dist) * math.cos(lat1),
        math.cos(ang_dist) - math.sin(lat1) * math.sin(lat2),
    )
    return math.degrees(lat2), math.degrees(lon2)


def bearing_and_distance(lat1_deg: float, lon1_deg: float, lat2_deg: float, lon2_deg: float) -> tuple[float, float]:
    r_earth = CONFIG["earth_radius_m"]
    lat1 = math.radians(lat1_deg)
    lon1 = math.radians(lon1_deg)
    lat2 = math.radians(lat2_deg)
    lon2 = math.radians(lon2_deg)

    dlon = lon2 - lon1
    x = math.sin(dlon) * math.cos(lat2)
    y = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlon)
    az = (math.degrees(math.atan2(x, y)) + 360.0) % 360.0

    sin_dlat = math.sin((lat2 - lat1) / 2.0)
    sin_dlon = math.sin(dlon / 2.0)
    a = sin_dlat**2 + math.cos(lat1) * math.cos(lat2) * sin_dlon**2
    dist_m = 2.0 * r_earth * math.asin(min(1.0, math.sqrt(a)))
    return az, dist_m


def elevation_angle_deg(obs_alt_m: float, target_alt_m: float, dist_m: float) -> float:
    if dist_m <= 1.0:
        return 0.0
    r_earth = CONFIG["earth_radius_m"]
    k_refr = CONFIG["refraction_k"]
    effective_drop_m = (1.0 - k_refr) * (dist_m**2) / (2.0 * r_earth)
    delta_h = (target_alt_m - effective_drop_m) - obs_alt_m
    return math.degrees(math.atan2(delta_h, dist_m))


def fetch_elevations_opentopodata(coords: list[tuple[float, float]]) -> list[float]:
    cache_path: Path = CONFIG["cache_path"]
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    results: list[float] = []
    missing_indices: list[int] = []
    missing_coords: list[tuple[float, float]] = []

    for idx, (lat, lon) in enumerate(coords):
        key = f"{lat:.5f},{lon:.5f}"
        if key in cache:
            results.append(float(cache[key]))
        else:
            results.append(0.0)
            missing_indices.append(idx)
            missing_coords.append((lat, lon))

    total_points = len(coords)
    cached_points = total_points - len(missing_coords)
    print(f"    Cache DEM : {cached_points}/{total_points} points en cache, {len(missing_coords)} à télécharger.", flush=True)

    batch_size = 100
    total_batches = (len(missing_coords) + batch_size - 1) // batch_size

    for batch_num, start in enumerate(range(0, len(missing_coords), batch_size), start=1):
        batch_coords = missing_coords[start : start + batch_size]
        batch_idx = missing_indices[start : start + batch_size]
        locations_param = "|".join(f"{lat:.5f},{lon:.5f}" for lat, lon in batch_coords)
        url = f"https://api.opentopodata.org/v1/srtm30m?locations={locations_param}"

        t0 = time.monotonic()
        resp = requests.get(url, timeout=25)
        resp.raise_for_status()
        payload = resp.json()
        elapsed = time.monotonic() - t0

        for offset, item in enumerate(payload.get("results", [])):
            elev = item.get("elevation")
            val = float(elev) if elev is not None else 0.0
            lat, lon = batch_coords[offset]
            cache[f"{lat:.5f},{lon:.5f}"] = val
            results[batch_idx[offset]] = val

        downloaded_so_far = min(start + batch_size, len(missing_coords))
        pct = (downloaded_so_far / len(missing_coords)) * 100.0 if missing_coords else 100.0
        print(
            f"    Téléchargement DEM : lot {batch_num}/{total_batches} "
            f"({downloaded_so_far}/{len(missing_coords)} points, {pct:.1f}%) en {elapsed:.2f}s",
            flush=True,
        )
        time.sleep(1.1)

    cache_path.write_text(json.dumps(cache), encoding="utf-8")
    return results


def compute_bands_and_horizon() -> tuple[np.ndarray, list[np.ndarray], np.ndarray]:
    log_step(1, 4, "Génération des rayons d'échantillonnage...")
    az_start = CONFIG["az_start_deg"]
    az_end = CONFIG["az_end_deg"]
    az_step = CONFIG["az_step_deg"]
    max_dist = CONFIG["max_dist_m"]
    dist_step = CONFIG["dist_step_m"]
    obs_alt = CONFIG["obs_alt_m"]
    obs_lat = CONFIG["obs_lat"]
    obs_lon = CONFIG["obs_lon"]

    azimuths = np.arange(az_start, az_end + az_step / 2.0, az_step)
    distances = np.arange(dist_step, max_dist + dist_step / 2.0, dist_step)

    ray_points: list[tuple[float, float, float, float]] = []
    for az in azimuths:
        for d in distances:
            lat_p, lon_p = destination_point(obs_lat, obs_lon, float(az), float(d))
            ray_points.append((float(az), float(d), lat_p, lon_p))

    log_step(2, 4, "Récupération des altitudes (MNT / OpenTopoData)...")
    elevations = fetch_elevations_opentopodata([(p[2], p[3]) for p in ray_points])

    log_step(3, 4, "Calcul des enveloppes par bande de distance...")
    bands_spec = CONFIG["distance_bands"]
    band_profiles = [np.full_like(azimuths, -99.0) for _ in bands_spec]
    overall_horizon = np.full_like(azimuths, -99.0)
    az_to_idx = {round(float(az), 4): i for i, az in enumerate(azimuths)}

    for (az, d, _, _), elev in zip(ray_points, elevations):
        ang = elevation_angle_deg(obs_alt, elev, d)
        idx = az_to_idx[round(az, 4)]
        if ang > overall_horizon[idx]:
            overall_horizon[idx] = ang
        for b_idx, (d_min, d_max, _, _, _) in enumerate(bands_spec):
            if d_min < d <= d_max and ang > band_profiles[b_idx][idx]:
                band_profiles[b_idx][idx] = ang

    return azimuths, band_profiles, overall_horizon


def assign_vertical_tiers(
    items: list[tuple[float, str, float, str]],
    min_az_gap: float,
    num_tiers: int,
) -> list[tuple[float, str, float, str, int]]:
    """
    Assign vertical tiers strictly at each item's real azimuth (no horizontal shift),
    keeping leader lines parallel and vertical.
    """
    sorted_items = sorted(items, key=lambda x: x[0])
    tier_last_az = [-999.0] * num_tiers
    placed: list[tuple[float, str, float, str, int]] = []

    for az, text, anchor_y, tier_kind in sorted_items:
        chosen_tier = 0
        for t_idx, last_az in enumerate(tier_last_az):
            if az - last_az >= min_az_gap:
                chosen_tier = t_idx
                break
        else:
            # Pick tier whose previous label is furthest away horizontally
            chosen_tier = min(range(num_tiers), key=lambda i: tier_last_az[i])

        tier_last_az[chosen_tier] = az
        placed.append((az, text, anchor_y, tier_kind, chosen_tier))

    return placed


def render_poster(
    azimuths: np.ndarray,
    band_profiles: list[np.ndarray],
    overall_horizon: np.ndarray,
    landmarks: list[Landmark],
    sectors: list[SectorBand],
) -> None:
    log_step(4, 4, "Rendu vectoriel du poster (SVG / PDF)...")
    exag = CONFIG["vertical_exaggeration"]
    bg_color = CONFIG["bg_color"]
    mask_color = CONFIG["foreground_mask_color"]
    az_start = CONFIG["az_start_deg"]
    az_end = CONFIG["az_end_deg"]
    obs_lat = CONFIG["obs_lat"]
    obs_lon = CONFIG["obs_lon"]
    obs_alt = CONFIG["obs_alt_m"]

    fig, ax = plt.subplots(figsize=CONFIG["figsize_inches"], dpi=CONFIG["dpi"])
    fig.patch.set_facecolor(bg_color)
    ax.set_facecolor(bg_color)

    scaled_bands = [prof * exag for prof in band_profiles]
    scaled_horizon = overall_horizon * exag

    all_band_values = np.concatenate(scaled_bands) if scaled_bands else scaled_horizon
    valley_floor_offset = 0.65
    y_min = float(np.min(all_band_values)) - valley_floor_offset
    base_label_y = float(np.max(scaled_horizon)) + 0.30
    tier_step_y = CONFIG["tier_step_y"]

    visible_items: list[tuple[float, str, float, str]] = []
    tol = CONFIG["visibility_tolerance_deg"]
    mode = CONFIG["label_mode"]
    show_sec = CONFIG["show_secondary_labels"]

    for lm in landmarks:
        if lm.tier == "secondary" and not show_sec:
            continue
        az, dist_m = bearing_and_distance(obs_lat, obs_lon, lm.lat, lm.lon)
        if az_start <= az <= az_end:
            raw_ang = elevation_angle_deg(obs_alt, lm.alt_m, dist_m)
            h_raw_at_az = float(np.interp(az, azimuths, overall_horizon))
            los_ok = raw_ang >= h_raw_at_az - tol
            should_show = True if mode == "peakfinder_curated" else los_ok
            status = "AFFICHE" if should_show else "MASQUE"
            print(
                f"    Repere [{lm.tier:9s}] {lm.name:26s} -> az={az:6.2f}°, dist={dist_m/1000:5.1f} km, "
                f"ang={raw_ang:5.2f}° vs hor={h_raw_at_az:5.2f}° [{status}]",
                flush=True,
            )
            if should_show:
                anchor_y = float(np.interp(az, azimuths, scaled_horizon))
                label_str = f"{lm.name} ({lm.alt_m} m)" if lm.tier != "ski" else f"Ski · {lm.name}"
                visible_items.append((az, label_str, anchor_y, lm.tier))

    placed_labels = assign_vertical_tiers(
        visible_items,
        CONFIG["min_az_gap_deg"],
        CONFIG["num_label_tiers"],
    )
    max_tier = max((t for _, _, _, _, t in placed_labels), default=0)
    highest_label_y = base_label_y + max_tier * tier_step_y + 1.35
    y_max = max(float(np.max(scaled_horizon)) + 2.2, highest_label_y)

    for sec in sectors:
        ax.axvspan(
            sec.az_min,
            sec.az_max,
            color=CONFIG["sector_band_color"],
            alpha=CONFIG["sector_band_alpha"],
            zorder=1,
        )
        mid_az = 0.5 * (sec.az_min + sec.az_max)
        if sec.y_pos == "top":
            ax.text(
                mid_az,
                y_max - 0.10,
                sec.name,
                ha="center",
                va="top",
                fontsize=CONFIG["sector_label_fontsize"],
                fontweight="bold",
                color=CONFIG["sector_label_color"],
                zorder=2,
            )
        else:
            ax.text(
                mid_az,
                y_min + 0.10,
                sec.name,
                ha="center",
                va="bottom",
                fontsize=CONFIG["sector_label_fontsize"],
                fontweight="bold",
                color=CONFIG["ink_secondary"],
                zorder=2,
            )

    bands_spec = CONFIG["distance_bands"]
    legend_handles = []
    fill_bottom = y_min - 10.0

    for idx_far_to_near, ((d_min, d_max, color, lw, alpha), scaled_prof) in enumerate(zip(bands_spec, scaled_bands)):
        z_line = 10 + idx_far_to_near * 2
        z_mask = z_line - 1

        ax.fill_between(azimuths, scaled_prof, fill_bottom, color=mask_color, zorder=z_mask)
        line_artist, = ax.plot(
            azimuths,
            scaled_prof,
            color=color,
            linewidth=lw,
            alpha=alpha,
            linestyle="-",
            solid_joinstyle="round",
            zorder=z_line,
        )
        legend_handles.append((z_line, line_artist, f"{int(d_min/1000)}–{int(d_max/1000)} km"))

    for az, text, anchor_y, tier_kind, tier_idx in placed_labels:
        if tier_kind == "primary":
            txt_color = CONFIG["ink_primary"]
            txt_size = CONFIG["primary_label_fontsize"]
            txt_weight = "bold"
            stem_lw = 0.65
        elif tier_kind == "ski":
            txt_color = CONFIG["ski_color"]
            txt_size = CONFIG["ski_label_fontsize"]
            txt_weight = "bold"
            stem_lw = 0.60
        else:
            txt_color = CONFIG["ink_secondary"]
            txt_size = CONFIG["secondary_label_fontsize"]
            txt_weight = "normal"
            stem_lw = 0.45

        label_y = base_label_y + tier_idx * tier_step_y

        # Strictly vertical, parallel leader line at exact azimuth az
        ax.plot(
            [az, az],
            [anchor_y, label_y],
            color=txt_color,
            linewidth=stem_lw,
            linestyle="-",
            alpha=0.80,
            zorder=24,
        )
        ax.text(
            az,
            label_y,
            text,
            ha="left",
            va="bottom",
            fontsize=txt_size,
            fontweight=txt_weight,
            color=txt_color,
            rotation=CONFIG["label_rotation_deg"],
            zorder=26,
        )

    ax.set_xlim(az_start, az_end)
    ax.set_ylim(y_min, y_max)
    ax.set_xticks([150, 160, 170, 180, 190, 200, 210, 220])
    ax.set_xticklabels(["150° SSE", "160°", "170°", "180° S", "190°", "200°", "210° SSO", "220°"])
    ax.set_yticks([])

    for spine in ["top", "right", "left"]:
        ax.spines[spine].set_visible(False)
    ax.spines["bottom"].set_color(CONFIG["ink_primary"])
    ax.spines["bottom"].set_linewidth(1.0)

    handles_sorted = [h[1] for h in sorted(legend_handles, key=lambda x: x[0], reverse=True)]
    labels_sorted = [h[2] for h in sorted(legend_handles, key=lambda x: x[0], reverse=True)]
    legend = ax.legend(
        handles_sorted,
        labels_sorted,
        title="Profondeur",
        loc="lower right",
        frameon=True,
        facecolor=bg_color,
        edgecolor="none",
        fontsize=7.0,
        title_fontsize=7.2,
    )
    legend.set_zorder(30)

    ax.text(
        0.5 * (az_start + az_end),
        y_max + 0.45,
        CONFIG["title_text"],
        ha="center",
        va="bottom",
        fontsize=CONFIG["title_fontsize"],
        fontweight="bold",
        color=CONFIG["ink_primary"],
        zorder=30,
    )
    ax.text(
        0.5 * (az_start + az_end),
        y_max + 0.08,
        CONFIG["subtitle_text"].format(alt=obs_alt, az_start=az_start, az_end=az_end),
        ha="center",
        va="bottom",
        fontsize=CONFIG["subtitle_fontsize"],
        color=CONFIG["ink_secondary"],
        zorder=30,
    )

    plt.tight_layout()
    plt.savefig(CONFIG["output_svg"], format="svg")
    print(f"    SVG enregistré : {CONFIG['output_svg']}", flush=True)
    if CONFIG["export_pdf"]:
        plt.savefig(CONFIG["output_pdf"], format="pdf")
        print(f"    PDF enregistré : {CONFIG['output_pdf']}", flush=True)
    plt.close(fig)


if __name__ == "__main__":
    t_start = time.monotonic()
    az_grid, bands_grid, horizon_grid = compute_bands_and_horizon()
    render_poster(az_grid, bands_grid, horizon_grid, LANDMARKS, SECTOR_BANDS)
    print(f"Terminé en {time.monotonic() - t_start:.1f}s.", flush=True)

