from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image

from panopy.config import load_project, Project
from panopy.engine import run
from tests.test_terrain import write_tile

ROOT = Path(__file__).resolve().parents[1]


class EngineTests(unittest.TestCase):
    def test_discovery_does_not_require_peaks_or_already_selected_osm_ids(self):
        project_path = ROOT / "projects" / "cintegabelle" / "project.yaml"
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            write_tile(base, np.ones((10, 10)) * 100)
            near = base / "near.json"
            near.write_text(json.dumps({"elements": [
                {"type": "node", "id": 123, "lat": 0.49, "lon": 0.5,
                 "tags": {"name": "Eglise test", "building": "church"}},
            ]}), encoding="utf-8")
            raw = load_project(project_path).model_dump()
            raw["observer"].update(lat=0.5, lon=0.5)
            raw["data"].update(dem_dir=base, peaks_file=base / "absent.json", near_file=near)
            output = StringIO()
            with redirect_stdout(output):
                run(Project.model_validate(raw), project_path, discover_only=True)
            self.assertIn("node/123", output.getvalue())

    def test_export_replays_effective_configuration_in_another_directory(self):
        project_path = ROOT / "projects" / "cintegabelle" / "project.yaml"
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            data = base / "data"
            write_tile(data, np.tile(np.linspace(80, 120, 10), (10, 1)))
            for name in ("peaks", "near"):
                (data / f"{name}.json").write_text('{"elements": []}', encoding="utf-8")
            raw = load_project(project_path).model_dump()
            raw["observer"].update(lat=0.5, lon=0.5, alt_m=90, az_start=150, az_end=210,
                                   az_step=2, max_dist_m=2000, dist_step_m=200)
            raw["data"].update(dem_dir=data, fonts_dir=base / "fonts",
                               peaks_file=data / "peaks.json", near_file=data / "near.json")
            raw["poster"].update(layer_edges_km=[0, 1, 2], accent_layers_km=[], max_auto=0)
            raw["landmarks"] = {"sectors": [], "peaks": [], "fixed": [], "near": [], "nudge_deg": {}}
            raw["execution"].update(outdir=base / "first", presets=["60x20"], themes=["night"],
                                     dpi=20, preview=True, preview_dpi=15)
            project = Project.model_validate(raw)
            run(project, project_path)
            output_base = project.poster.output_base
            effective = project.execution.outdir / f"{output_base}_60x20_night_effective.yaml"
            replay = load_project(effective)
            self.assertEqual(replay, project)
            updated = replay.model_dump()
            updated["execution"]["outdir"] = base / "second"
            run(Project.model_validate(updated), effective)
            for suffix in (".svg", ".pdf", ".png", "_preview.png"):
                path = Path(f"{output_base}_60x20_night{suffix}")
                first, second = base / "first" / path, base / "second" / path
                self.assertGreater(first.stat().st_size, 0)
                self.assertGreater(second.stat().st_size, 0)
                if suffix.endswith(".png"):
                    with Image.open(first) as a, Image.open(second) as b:
                        np.testing.assert_array_equal(np.asarray(a), np.asarray(b))
            self.assertTrue((base / "second" / f"{output_base}_60x20_night_manifest.json").is_file())


if __name__ == "__main__":
    unittest.main()
