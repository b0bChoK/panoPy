from __future__ import annotations

import math
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.collections import LineCollection
from matplotlib.colors import to_rgb
from matplotlib.lines import Line2D
from matplotlib.patches import Polygon, Rectangle

from .config import Project
from .drawing import save_fig, lerp, smooth, dms, spaced, compass_name, spread_positions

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

def draw_cartouche(fig, P, C, entries, fs, W, H, OBS):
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

def render(project: Project, D, P, preset, theme, *, image_only: bool = False):
    args = project.execution
    OBS = project.observer.model_dump()
    STYLE = {k: v.model_dump() for k, v in project.typography.labels.items()}
    MARKERS = project.typography.markers
    SECTORS = [(s.name, s.az_min, s.az_max, s.position) for s in project.landmarks.sectors]
    T = project.themes[theme].model_dump(exclude_none=True)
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
        rng = np.random.default_rng(T["stars_seed"])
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
    fig.text(mg["left"] / W, P["sub_y_cm"] / H, subtitle_text(project),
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
        draw_cartouche(fig, P, C, entries, fs, W, H, OBS)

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
    if image_only:
        from io import BytesIO
        output = BytesIO()
        fig.savefig(output, format="png", dpi=args.preview_dpi, facecolor=fig.get_facecolor())
        plt.close(fig)
        return output.getvalue()
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    base = outdir / f"{P['output_base']}_{preset}_{theme}"
    outputs = []
    for ext in (ext for ext in args.formats if ext != "png" and args.mode == "export"):
        p = save_fig(fig, f"{base}.{ext}", dpi=args.dpi, facecolor=fig.get_facecolor())
        outputs.append(p)
        print(f"Enregistré : {p}")
    if args.preview or args.mode == "preview":
        p = save_fig(fig, f"{base}_preview.png", dpi=args.preview_dpi, facecolor=fig.get_facecolor())
        outputs.append(p)
        print(f"Enregistré : {p} (sans grain)")
    if args.mode == "export" and T["grain"] and not args.no_grain and "png" in args.formats:
        add_grain(fig, T["grain_strength"], T["grain_rgb"], seed=T["grain_seed"])
    if args.mode == "export" and "png" in args.formats:
        p = save_fig(fig, f"{base}.png", dpi=args.dpi, facecolor=fig.get_facecolor())
        outputs.append(p)
        print(f"Enregistré : {p}")
    plt.close(fig)
    return outputs


def subtitle_text(project: Project) -> str:
    observer, poster = project.observer, project.poster
    parts = [f"Vue depuis {observer.place_name}" if poster.subtitle is None else poster.subtitle]
    if poster.subtitle_coordinates:
        parts.extend([dms(observer.lat, "N", "S"), dms(observer.lon, "E", "O")])
    if poster.subtitle_altitude:
        parts.append(f"altitude {observer.alt_m:.0f} m")
    return "  ·  ".join(part for part in parts if part)
