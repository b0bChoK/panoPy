from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from panopy.config import Project, load_project
from panopy.engine import run
from panopy.guide import estimate_visibility, local_candidates, reframe, search_online, select_candidate
from panopy.workspace import save_project
from tests.test_workflow import small_project


def element(osm_id, name, lat, lon, **tags):
    return {"type": "node", "id": osm_id, "lat": lat, "lon": lon,
            "tags": {"name": name, **tags}}


class GuideTests(unittest.TestCase):
    def test_distance_adjusts_strata_without_changing_original(self):
        with tempfile.TemporaryDirectory() as directory:
            project = small_project(Path(directory))
            shorter = reframe(project, 180, 60, 1.1)
            self.assertEqual(shorter.poster.layer_edges_km, [0, 1.1])
            self.assertEqual(shorter.observer.max_dist_m, 1100)
            longer = reframe(project, 180, 60, 3.0)
            self.assertEqual(longer.poster.layer_edges_km, [0, 1, 2, 3])
            self.assertEqual(project.poster.layer_edges_km, [0, 1, 2])
            with self.assertRaisesRegex(ValueError, "pas radial"):
                reframe(project, 180, 60, 0.1)

    def test_local_search_filters_outside_view_and_keeps_homonyms(self):
        with tempfile.TemporaryDirectory() as directory:
            project = small_project(Path(directory))
            payload = {"elements": [
                element(1, "Pic d'Été", 0.49, 0.5, natural="peak", ele="120"),
                element(2, "Pic d'Été", 0.49, 0.501, natural="peak", ele="130"),
                element(3, "Pic d'Été", 0.51, 0.5, natural="peak"),
            ]}
            project.data.peaks_file.write_text(json.dumps(payload), encoding="utf-8")
            found = local_candidates(project, "ete")
            self.assertEqual({p.osm_id for p in found}, {"node/1", "node/2"})

    def test_chosen_peak_keeps_exact_identity_after_search_and_reopening(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(StringIO()):
            base = Path(directory)
            project = small_project(base)
            payload = {"elements": [
                element(1, "Pic Homonyme", 0.49, 0.5, natural="peak", ele="120"),
                element(2, "Pic Homonyme", 0.49, 0.501, natural="peak", ele="130"),
            ]}
            project.data.peaks_file.write_text(json.dumps(payload), encoding="utf-8")
            candidate = next(p for p in local_candidates(project, "Homonyme") if p.osm_id == "node/1")
            updated = select_candidate(project, candidate, "primary")
            saved = save_project(updated, base / "selected.yaml")
            project.data.peaks_file.write_text('{"elements":[]}', encoding="utf-8")
            reloaded = load_project(saved)
            raw = reloaded.model_dump()
            raw["execution"]["mode"] = "preview"
            raw["poster"].update(hidden_policy="drop", hidden_tol_deg=0)
            log = StringIO()
            with redirect_stdout(log):
                run(Project.model_validate(raw), saved)
            self.assertIn("node/1", log.getvalue())
            self.assertNotIn("node/2", log.getvalue())
            self.assertIn("[masqué]", log.getvalue())
            self.assertIn("1 étiquettes", log.getvalue())
            raw["landmarks"]["peaks"][0]["force_display"] = False
            filtered_log = StringIO()
            with redirect_stdout(filtered_log):
                run(Project.model_validate(raw), saved)
            self.assertIn("0 étiquettes", filtered_log.getvalue())
            self.assertEqual(reloaded.landmarks.peaks[0].lat, candidate.lat)

    def test_visibility_uses_terrain_and_search_online_is_explicit(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(StringIO()):
            project = small_project(Path(directory))
            raw = project.model_dump()
            raw["data"]["user_agent"] = "test/1.0 (contact@example.com)"
            project = Project.model_validate(raw)
            payload = {"elements": [element(7, "Tour locale", 0.49, 0.5, height="20")]}
            with patch("panopy.guide.requests.Session") as session:
                session.return_value.__enter__.return_value.post.return_value.json.return_value = payload
                result = search_online(project, "Tour")
                self.assertEqual(result[0].osm_id, "node/7")
                self.assertEqual(result[0].height, 20)
                self.assertEqual(len(estimate_visibility(project, result)), 1)
                updated = select_candidate(project, result[0], "primary")
                self.assertEqual(updated.landmarks.near[0].lat, result[0].lat)
                self.assertEqual(updated.landmarks.near[0].h_m, 20)
                session.return_value.__enter__.return_value.post.assert_called_once()

    def test_removed_summit_is_not_readded_automatically(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(StringIO()):
            base = Path(directory)
            project = small_project(base)
            project.data.peaks_file.write_text(json.dumps({"elements": [
                element(4, "Pic Test", 0.49, 0.5, natural="peak", ele="100")
            ]}), encoding="utf-8")
            raw = project.model_dump()
            raw["poster"].update(max_auto=1, hidden_policy="keep")
            raw["execution"].update(mode="preview", use_cache=False)
            crest = {"az": 180.0, "lat": 0.49, "lon": 0.5, "alt": 100.0, "dist": 1100.0}
            with patch("panopy.geometry.Geometry.crest_candidates", return_value=[crest]):
                included, excluded = StringIO(), StringIO()
                with redirect_stdout(included):
                    result = run(Project.model_validate(raw), base / "project.yaml")
                raw["landmarks"]["excluded_peaks"] = ["Pic Test"]
                with redirect_stdout(excluded):
                    run(Project.model_validate(raw), base / "project.yaml")
            self.assertIn("1 étiquettes (1 automatiques)", included.getvalue())
            self.assertIn("0 étiquettes (0 automatiques)", excluded.getvalue())
            self.assertEqual(result.automatic_peaks, ["Pic Test"])

    def test_failed_or_invalid_online_response_is_not_hidden(self):
        with tempfile.TemporaryDirectory() as directory:
            raw = small_project(Path(directory)).model_dump()
            raw["data"]["user_agent"] = "test/1.0 (contact@example.com)"
            project = Project.model_validate(raw)
            with patch("panopy.guide.requests.Session") as session:
                session.return_value.__enter__.return_value.post.return_value.json.return_value = {"remark": "error"}
                with self.assertRaisesRegex(ValueError, "invalide|Overpass"):
                    search_online(project, "lieu")
            with self.assertRaisesRegex(ValueError, "trois"):
                search_online(project, "ab")


if __name__ == "__main__":
    unittest.main()
