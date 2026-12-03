from __future__ import annotations

from io import BytesIO
import math

import matplotlib.pyplot as plt
import numpy as np

from .config import Project
from .drawing import pick_font
from .engine import RENDER_LOCK, rendering_context
from .prepare import Entry, measure_entry
from .render import render


def sector_svg(project: Project) -> str:
    start, end = project.observer.az_start, project.observer.az_end
    points = [(160 + 112 * math.sin(math.radians(a)), 145 - 112 * math.cos(math.radians(a)))
              for a in np.linspace(start, end, 80)]
    polygon = "160,145 " + " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 300" '
        'role="img" aria-label="Secteur du panorama oriente vers le nord" style="max-height:260px;width:100%">'
        '<circle cx="160" cy="145" r="112" fill="none" stroke="currentColor" opacity=".35"/>'
        '<circle cx="160" cy="145" r="56" fill="none" stroke="currentColor" opacity=".2"/>'
        f'<polygon points="{polygon}" fill="#5588aa" fill-opacity=".35" stroke="#5588aa"/>'
        '<circle cx="160" cy="145" r="4" fill="currentColor"/>'
        '<g fill="currentColor" text-anchor="middle" font-size="14">'
        '<text x="160" y="20">N</text><text x="290" y="150">E</text>'
        '<text x="160" y="280">S</text><text x="30" y="150">O</text>'
        f'<text x="160" y="300">{start:g}° – {end:g}° · {project.observer.max_dist_m / 1000:g} km</text>'
        '</g></svg>'
    )


def relief_image(data: dict) -> bytes:
    with RENDER_LOCK:
        fig, ax = plt.subplots(figsize=(10, 2.8), dpi=100)
        for layer, span in zip(reversed(data["layers"]), reversed(data["spans"])):
            ax.plot(data["az_f"], layer, label=f"{span[0]:g}–{span[1]:g} km", linewidth=1)
        ax.set_xlabel("Direction du regard (°)")
        ax.set_ylabel("Angle apparent (°)")
        ax.legend(ncol=4, fontsize=7)
        ax.grid(alpha=0.2)
        fig.tight_layout()
        output = BytesIO()
        fig.savefig(output, format="png")
        plt.close(fig)
        return output.getvalue()


def style_sample(project: Project, preset: str, theme: str) -> bytes:
    """Echantillon du vrai compositeur, sans lecture du terrain ni des extraits OSM."""
    with RENDER_LOCK, rendering_context(project):
        raw = project.model_dump()
        raw["execution"]["preview_dpi"] = min(45, project.execution.preview_dpi)
        project = Project.model_validate(raw)
        params = project.parameters(preset)
        az = np.linspace(project.observer.az_start, project.observer.az_end, 121)
        x = np.linspace(0, 1, len(az))
        spans = list(zip(params["layer_edges_km"][:-1], params["layer_edges_km"][1:]))
        layers = [0.4 + 0.6 * np.sin(x * 13 + i) ** 2 + i * 0.08 for i in range(len(spans))]
        sil = np.max(layers, axis=0)
        serif, sans = pick_font(params["serif"]), pick_font(params["sans"])
        entries = []
        width, height = params["poster_cm"]
        figure = plt.figure(figsize=(width / 2.54, height / 2.54), dpi=project.observer.dpi)
        renderer = figure.canvas.get_renderer()

        def text_width(text, family, size, weight="normal", style="normal"):
            artist = figure.text(0, 0, text, fontfamily=family, fontsize=size, fontweight=weight, fontstyle=style)
            value = artist.get_window_extent(renderer).width / figure.dpi * 2.54
            artist.remove()
            return value

        for i, kind in enumerate(("primary", "secondary", "auto", "near", "site", "ski")):
            label = project.typography.labels[kind]
            pos = float(az[int((i + 1) * (len(az) - 1) / 7)])
            entry = Entry({"primary": "Sommet principal", "secondary": "Sommet secondaire", "auto": "Sommet automatique",
                           "near": "Lieu proche", "site": "Site remarquable", "ski": "Ski · Station"}[kind],
                          "2 000 m" if kind != "near" else "12 km", kind, pos,
                          float(np.interp(pos, az, sil)), dist_m=12_000)
            entries.append(measure_entry(entry, params, label.model_dump(), {"serif": serif, "sans": sans}, text_width))
        plt.close(figure)
        data = dict(serif=serif, sans=sans, az_f=az, sil=sil, layers=layers,
                    spans=spans, reps=[(lo + hi) * 500 for lo, hi in spans],
                    y_min=float(sil.min()) - params["valley_pad_deg"], entries=entries, places=[], accent_az=None)
        return render(project, data, params, preset, theme, image_only=True)
