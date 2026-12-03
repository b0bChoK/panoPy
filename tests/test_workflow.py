from contextlib import redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from panopy.cache import CacheError
from panopy.cli import apply_overrides, main, parser
from panopy.config import load_project, Project
from panopy.engine import framing_relief, preview_project, run
from panopy.terrain import LocalTerrain
from panopy.workspace import clone_project, save_project
from tests.test_terrain import write_tile

ROOT = Path(__file__).resolve().parents[1]


def small_project(base: Path) -> Project:
    data = base / "data"
    write_tile(data, np.tile(np.linspace(80, 120, 10), (10, 1)))
    for name in ("peaks", "near"):
        (data / f"{name}.json").write_text('{"elements": []}', encoding="utf-8")
    raw = load_project(ROOT / "projects" / "cintegabelle" / "project.yaml").model_dump()
    raw["observer"].update(lat=0.5, lon=0.5, alt_m=90, az_start=150, az_end=210,
                           az_step=2, max_dist_m=2000, dist_step_m=200)
    raw["data"].update(dem_dir=data, fonts_dir=base / "fonts",
                       peaks_file=data / "peaks.json", near_file=data / "near.json")
    raw["poster"].update(layer_edges_km=[0, 1, 2], accent_layers_km=[], max_auto=0)
    raw["landmarks"] = {"sectors": [], "peaks": [], "fixed": [], "near": [], "nudge_deg": {}}
    raw["execution"].update(outdir=base / "out", cache_dir=base / "cache",
                             presets=["60x20"], themes=["night"], dpi=20, preview_dpi=20)
    return Project.model_validate(raw)


class WorkflowTests(unittest.TestCase):
    def test_preview_only_is_pixel_identical_to_final_supplementary_preview(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(StringIO()):
            base = Path(directory)
            project = small_project(base)
            raw = project.model_dump()
            raw["execution"].update(mode="preview", preview=True)
            preview = run(Project.model_validate(raw), base / "project.yaml")
            self.assertEqual(len(preview.outputs), 1)
            self.assertFalse(any((base / "out").glob("*.svg")))
            self.assertFalse(any((base / "out").glob("*.pdf")))
            expected = preview.outputs[0].read_bytes()
            raw["execution"].update(mode="export", formats=["png"], outdir=base / "final")
            final = run(Project.model_validate(raw), base / "project.yaml")
            image = next(p for p in final.outputs if p.name.endswith("_preview.png"))
            self.assertEqual(expected, image.read_bytes())
            self.assertEqual(final.cache.preparation_hits, 1)
            with Image.open(BytesIO(expected)) as a:
                w, h = project.formats["60x20"].poster_cm
                self.assertEqual(a.size, (int(w / 2.54 * 20), int(h / 2.54 * 20)))

    def test_cache_invalidation_distinguishes_style_layout_and_terrain(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(StringIO()):
            base = Path(directory)
            raw = small_project(base).model_dump()
            raw["execution"]["mode"] = "preview"
            first = run(Project.model_validate(raw), base / "project.yaml")
            self.assertGreater(first.cache.sample_misses, 0)
            raw["themes"]["night"]["colors"]["paper"] = "#112233"
            with patch.object(LocalTerrain, "_load", side_effect=AssertionError("MNT ne doit pas etre recharge")):
                warm = run(Project.model_validate(raw), base / "project.yaml")
            self.assertEqual(warm.cache.preparation_hits, 1)
            raw["poster"]["valley_pad_deg"] = 0.4
            with patch.object(LocalTerrain, "_load", side_effect=AssertionError("Echantillons deja en cache")):
                layout = run(Project.model_validate(raw), base / "project.yaml")
            self.assertEqual(layout.cache.preparation_misses, 1)
            self.assertGreater(layout.cache.sample_hits, 0)
            write_tile(base / "data", np.tile(np.linspace(100, 140, 10), (10, 1)))
            changed = run(Project.model_validate(raw), base / "project.yaml")
            self.assertGreater(changed.cache.sample_misses, 0)
            raw["execution"]["use_cache"] = False
            fresh = run(Project.model_validate(raw), base / "project.yaml")
            self.assertEqual(fresh.cache.preparation_hits, 0)

    def test_label_diagnostics_are_replayed_from_cache_without_preparing_again(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            raw = small_project(base).model_dump()
            raw["execution"]["mode"] = "preview"
            raw["poster"].update(hidden_policy="drop", show_secondary=False)
            raw["landmarks"]["peaks"] = [
                dict(name="Retire", tier="primary", altitude_hint_m=None, lat=0.49, lon=0.5),
                dict(name="Force", tier="primary", altitude_hint_m=None, lat=0.49, lon=0.5, force_display=True),
                dict(name="Desactive", tier="primary", altitude_hint_m=None, enabled=False),
                dict(name="Secondaire", tier="secondary", altitude_hint_m=None),
            ]
            project = Project.model_validate(raw)
            cold, warm, uncached = StringIO(), StringIO(), StringIO()
            with redirect_stdout(cold), patch("panopy.geometry.Geometry.refine_summit", return_value=(0.49, 0.5, 0, 0)):
                first = run(project, base / "project.yaml")
            expected = first.outputs[0].read_bytes()
            with redirect_stdout(warm), patch("panopy.engine.prepare", side_effect=AssertionError("Preparation en cache")), \
                    patch.object(LocalTerrain, "_load", side_effect=AssertionError("Pas de lecture MNT")):
                cached = run(project, base / "project.yaml")
            self.assertEqual(cached.cache.preparation_hits, 1)
            self.assertEqual(cached.outputs[0].read_bytes(), expected)
            self.assertIn("Diagnostics de preparation (repris du cache)", warm.getvalue())
            raw["execution"]["use_cache"] = False
            with redirect_stdout(uncached), patch("panopy.geometry.Geometry.refine_summit", return_value=(0.49, 0.5, 0, 0)):
                run(Project.model_validate(raw), base / "project.yaml")
            for log in (cold.getvalue(), warm.getvalue(), uncached.getvalue()):
                self.assertIn("Retire", log)
                self.assertIn("étiquette retirée : masquée par le relief, politique drop", log)
                self.assertIn("étiquette conservée en pointillés : affichage forcé", log)
                self.assertRegex(log, r"Desactive\s+\[non affiché : désactivé dans le projet\]")
                self.assertRegex(log, r"Secondaire\s+\[non affiché : sommets secondaires désactivés\]")
                self.assertIn("1 étiquettes", log)
            with np.load(next((base / "cache" / "preparation").glob("*.npz")), allow_pickle=False) as saved:
                diagnostics = json.loads(str(saved["metadata"].item()))["diagnostics"]
            self.assertIn(diagnostics, cold.getvalue())
            self.assertIn(diagnostics, warm.getvalue())

    def test_observer_grid_and_osm_changes_do_not_reuse_stale_preparation(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(StringIO()):
            base = Path(directory)
            raw = small_project(base).model_dump()
            raw["execution"]["mode"] = "preview"
            run(Project.model_validate(raw), base / "project.yaml")
            raw["observer"]["az_step"] = 1
            changed = run(Project.model_validate(raw), base / "project.yaml")
            self.assertGreater(changed.cache.sample_misses, 0)
            (base / "data" / "peaks.json").write_text('{"elements": [], "version": 0.6}', encoding="utf-8")
            osm = run(Project.model_validate(raw), base / "project.yaml")
            self.assertEqual(osm.cache.preparation_misses, 1)
            self.assertGreater(osm.cache.sample_hits, 0)

    def test_corrupt_cache_is_an_explicit_error_not_a_silent_fallback(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(StringIO()):
            base = Path(directory)
            raw = small_project(base).model_dump()
            raw["execution"]["mode"] = "preview"
            project = Project.model_validate(raw)
            run(project, base / "project.yaml")
            next((base / "cache" / "preparation").glob("*.npz")).write_bytes(b"corrupt")
            with self.assertRaisesRegex(CacheError, "--no-cache"):
                run(project, base / "project.yaml")

    def test_fast_preview_does_not_change_source_or_final_grid(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(StringIO()):
            base = Path(directory)
            raw = small_project(base).model_dump()
            raw["observer"]["az_step"] = 0.1
            raw["execution"].update(mode="preview", preview_quality="fast")
            project = Project.model_validate(raw)
            result = run(project, base / "project.yaml")
            self.assertEqual(result.project.observer.az_step, 0.25)
            self.assertEqual(project.observer.az_step, 0.1)
            replay = load_project(base / "out" / "pyrenees_poster_60x20_night_preview_effective.yaml")
            self.assertEqual(replay.observer.az_step, 0.25)
            raw["observer"]["az_step"] = 60.0
            self.assertEqual(preview_project(Project.model_validate(raw)).observer.az_step, 60.0)
            raw["observer"]["az_step"] = 0.1
            raw["execution"].update(mode="export", formats=["png"])
            final = run(Project.model_validate(raw), base / "project.yaml")
            self.assertEqual(final.project.observer.az_step, 0.1)

    def test_clone_save_and_modern_cli_are_independent_of_working_directory(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(StringIO()):
            base = Path(directory)
            original = small_project(base)
            source = save_project(original, base / "source.yaml")
            destination = base / "nested" / "project.yaml"
            main(["--project", str(source), "init", str(destination)])
            clone = load_project(destination)
            self.assertEqual(clone.data, original.data)
            self.assertNotEqual(clone.execution.outdir, original.execution.outdir)
            with self.assertRaises(FileExistsError):
                save_project(original, source)
            args = parser().parse_args(["preview", "--project", str(destination), "--theme", "night",
                                       "--quality", "faithful", "--no-cache"])
            updated = apply_overrides(clone, args)
            self.assertEqual(updated.execution.mode, "preview")
            self.assertFalse(updated.execution.use_cache)
            fresh = clone_project(original, base / "new-view" / "project.yaml", empty_landmarks=True)
            self.assertNotEqual(fresh.data.peaks_file, original.data.peaks_file)
            self.assertEqual(fresh.landmarks.peaks, [])

    def test_conflicting_modern_and_legacy_actions_fail_before_execution(self):
        with patch("sys.stderr", new_callable=StringIO):
            with self.assertRaises(SystemExit) as result:
                main(["export", "--validate"])
            self.assertEqual(result.exception.code, 2)

    def test_framing_relief_needs_no_osm_and_matches_full_preparation(self):
        from panopy.geometry import Geometry
        from panopy.prepare import prepare
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(StringIO()):
            base = Path(directory)
            project = small_project(base)
            with LocalTerrain(project.data.dem_dir) as terrain:
                expected = prepare(project, project.parameters("60x20"), Geometry(project.observer, terrain))
            project.data.peaks_file.unlink()
            project.data.near_file.unlink()
            with patch("panopy.osm.load_osm", side_effect=AssertionError("Pas de lecture OSM")):
                actual = framing_relief(project, base / "project.yaml")
            for key in ("az_f", "layers", "sil"):
                np.testing.assert_array_equal(actual[key], expected[key])
            self.assertEqual(actual["spans"], expected["spans"])

    def test_subtitle_customization_changes_render_without_recalculating_terrain(self):
        from panopy.drawing import dms
        from panopy.render import subtitle_text
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(StringIO()):
            base = Path(directory)
            project = small_project(base)
            self.assertEqual(subtitle_text(project),
                             f"Vue depuis {project.observer.place_name}  ·  {dms(0.5, 'N', 'S')}  ·  "
                             f"{dms(0.5, 'E', 'O')}  ·  altitude 90 m")
            raw = project.model_dump()
            raw["execution"]["mode"] = "preview"
            first = run(Project.model_validate(raw), base / "project.yaml").outputs[0].read_bytes()
            raw["poster"].update(subtitle="Mon sous-titre", subtitle_coordinates=False, subtitle_altitude=False)
            changed = Project.model_validate(raw)
            self.assertEqual(subtitle_text(changed), "Mon sous-titre")
            with patch.object(LocalTerrain, "_load", side_effect=AssertionError("MNT en cache")):
                result = run(changed, base / "project.yaml")
            self.assertNotEqual(first, result.outputs[0].read_bytes())
            self.assertEqual(result.cache.preparation_hits, 1)

    def test_disabled_landmarks_keep_configuration_without_rendering_or_resolution(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(StringIO()):
            base = Path(directory)
            raw = small_project(base).model_dump()
            raw["execution"]["mode"] = "preview"
            raw["poster"].update(max_auto=1, hidden_policy="keep")
            raw["landmarks"]["peaks"] = [dict(name="Masque", tier="primary", altitude_hint_m=120, enabled=False)]
            raw["landmarks"]["near"] = [dict(name="Tour", osm_id="node/999", h_m=20, ridge=True, enabled=False)]
            raw["landmarks"]["fixed"] = [dict(name="Site", lat=0.49, lon=0.5, alt_m=120, tier="site", enabled=False)]
            project = Project.model_validate(raw)
            project.data.peaks_file.write_text(json.dumps({"elements": [
                dict(type="node", id=9, lat=0.49, lon=0.5, tags={"name": "Masque", "natural": "peak", "ele": "100"})
            ]}), encoding="utf-8")
            log = StringIO()
            crest = dict(az=180, lat=0.49, lon=0.5, alt=100, dist=1100)
            with redirect_stdout(log), patch("panopy.geometry.Geometry.crest_candidates", return_value=[crest]):
                result = run(project, base / "project.yaml")
            self.assertIn("0 étiquettes", log.getvalue())
            self.assertEqual(result.landmark_details, [])
            self.assertEqual(result.project.landmarks, project.landmarks)


if __name__ == "__main__":
    unittest.main()
