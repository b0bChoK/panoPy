from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
import requests
from unittest.mock import patch

from panopy.config import Project, load_project
from panopy.engine import run
from panopy.guide import (Candidate, aligned_details, apply_landmark_rows, candidate_rows, contact_agent,
                          contact_parts, duplicate_format, estimate_visibility, landmark_rows, local_candidates,
                          geocoder_elements, local_search, reframe, search_online, select_candidate, selected_peak_positions)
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
            payload = [dict(osm_type="node", osm_id=7, lat="0.49", lon="0.5", name="Tour locale",
                            category="man_made", type="water_tower", extratags={"height": "20"})]
            with patch("panopy.guide.Session") as session, patch("panopy.guide.sleep"):
                response = session.return_value.__enter__.return_value.get.return_value
                response.status_code = 200
                response.json.return_value = payload
                result = search_online(project, "Tour")
                self.assertEqual(result[0].osm_id, "node/7")
                self.assertEqual(result[0].height, 20)
                self.assertEqual(len(estimate_visibility(project, result)), 1)
                updated = select_candidate(project, result[0], "primary")
                self.assertEqual(updated.landmarks.near[0].lat, result[0].lat)
                self.assertEqual(updated.landmarks.near[0].h_m, 20)
                session.return_value.__enter__.return_value.get.assert_called_once()
                self.assertEqual(local_search(project, "Tour")[0][0].osm_id, "node/7")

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
            with patch("panopy.guide.Session") as session, patch("panopy.guide.sleep"):
                response = session.return_value.__enter__.return_value.get.return_value
                response.status_code = 200
                response.json.return_value = {"remark": "error"}
                with self.assertRaisesRegex(ValueError, "invalide|Nominatim"):
                    search_online(project, "lieu")
            with self.assertRaisesRegex(ValueError, "trois"):
                search_online(project, "ab")

    def test_overview_preserves_manual_data_promotes_auto_and_excludes_removals(self):
        with tempfile.TemporaryDirectory() as directory:
            project = small_project(Path(directory))
            raw = project.model_dump()
            raw["landmarks"]["near"] = [dict(name="Tour", lat=0.49, lon=0.5, h_m=20, ridge=True)]
            project = Project.model_validate(raw)
            details = [dict(key="auto:node/7", name="Pic Test", lat=0.49, lon=0.501, altitude=120,
                            azimuth=180, distance_m=1100, hidden=False, osm_id="node/7")]
            rows = landmark_rows(project, details)
            unchanged = apply_landmark_rows(project, rows, details)
            self.assertEqual(unchanged.landmarks, project.landmarks)
            rows[1]["importance"] = "Principal"
            selected = apply_landmark_rows(project, rows, details)
            self.assertEqual(selected.landmarks.peaks[0].osm_id, "node/7")
            self.assertEqual(selected.landmarks.peaks[0].tier, "primary")
            self.assertTrue(selected.landmarks.peaks[0].force_display)
            self.assertEqual(selected.landmarks.near[0], project.landmarks.near[0])
            removed = apply_landmark_rows(project, rows[:1], details)
            self.assertIn("Pic Test", removed.landmarks.excluded_peaks)

    def test_overview_conversion_requires_location_and_can_be_reopened(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            raw = small_project(base).model_dump()
            raw["landmarks"]["peaks"] = [dict(name="Pic Test", tier="primary", altitude_hint_m=120)]
            project = Project.model_validate(raw)
            rows = landmark_rows(project, [])
            rows[0]["category"] = "Site"
            with self.assertRaisesRegex(ValueError, "position et son altitude"):
                apply_landmark_rows(project, rows, [])
            details = [dict(key="peaks:0", name="Pic Test", lat=0.49, lon=0.5, altitude=120,
                            azimuth=180, distance_m=1100, hidden=True, osm_id="node/7")]
            converted = apply_landmark_rows(project, rows, details)
            self.assertEqual(converted.landmarks.fixed[0].alt_m, 120)
            self.assertEqual(converted.landmarks.fixed[0].tier, "site")
            self.assertIn("Pic Test", converted.landmarks.excluded_peaks)
            restored = load_project(save_project(converted, base / "converted.yaml"))
            rows = landmark_rows(restored, [])
            rows[0].update(category="Sommet", importance="Secondaire", enabled=False)
            summit = apply_landmark_rows(restored, rows, [])
            self.assertFalse(summit.landmarks.peaks[0].enabled)
            self.assertEqual(summit.landmarks.peaks[0].lat, 0.49)

    def test_partial_local_search_and_contact_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            project = small_project(Path(directory))
            project.data.peaks_file.write_text(json.dumps({"elements": [
                element(1, "Pic Test", 0.49, 0.5, natural="peak")
            ]}), encoding="utf-8")
            project.data.near_file.unlink()
            points, missing = local_search(project, "Test")
            self.assertEqual(points[0].osm_id, "node/1")
            self.assertEqual(missing, [str(project.data.near_file)])
            agent = contact_agent("Poster Test", "contact@example.com")
            self.assertEqual(contact_parts(agent), ("Poster Test", "contact@example.com"))
            with self.assertRaises(ValueError):
                contact_agent("Poster Test", "")

    def test_custom_format_keeps_layout_and_rejects_invalid_space(self):
        with tempfile.TemporaryDirectory() as directory:
            project = small_project(Path(directory))
            added = duplicate_format(project, "60x20", "Mon poster", 70, 25)
            self.assertEqual(added.formats["Mon poster"].poster_cm, (70, 25))
            self.assertEqual(added.formats["Mon poster"].margins_cm, project.formats["60x20"].margins_cm)
            self.assertNotIn("Mon poster", project.formats)
            with self.assertRaises(ValueError):
                duplicate_format(project, "60x20", "Trop petit", 10, 8)
            with self.assertRaises(ValueError):
                duplicate_format(project, "60x20", "60x20", 70, 25)

    def test_overview_metadata_survives_row_removal_without_using_wrong_coordinates(self):
        with tempfile.TemporaryDirectory() as directory:
            raw = small_project(Path(directory)).model_dump()
            raw["poster"]["max_auto"] = 2
            raw["landmarks"]["peaks"] = [
                dict(name="A", tier="primary", altitude_hint_m=120),
                dict(name="B", tier="secondary", altitude_hint_m=130),
            ]
            details = [dict(key=f"peaks:{i}", name=name, lat=0.49, lon=lon, altitude=alt,
                            azimuth=180, distance_m=1100, hidden=False, osm_id=f"node/{i+1}")
                       for i, (name, lon, alt) in enumerate((("A", 0.5, 120), ("B", 0.501, 130)))]
            details.append(dict(key="auto:node/7", name="C", lat=0.49, lon=0.502, altitude=140,
                                azimuth=181, distance_m=1200, hidden=False, osm_id="node/7"))
            project = Project.model_validate(raw)
            rows = landmark_rows(project, details)
            updated = apply_landmark_rows(project, rows[1:], details)
            rebased = aligned_details(updated, details)
            self.assertEqual(rebased[0]["key"], "peaks:0")
            self.assertEqual(rebased[0]["name"], "B")
            self.assertEqual(rebased[0]["lon"], 0.501)
            self.assertEqual(rebased[1]["name"], "C")
            rows = landmark_rows(updated, rebased)
            rows[0]["category"] = "Site"
            converted = apply_landmark_rows(updated, rows, rebased)
            self.assertEqual(converted.landmarks.fixed[0].lon, 0.501)

    def test_overview_reveals_only_the_secondary_summit_chosen_by_user(self):
        with tempfile.TemporaryDirectory() as directory:
            raw = small_project(Path(directory)).model_dump()
            raw["poster"]["show_secondary"] = False
            raw["landmarks"]["peaks"] = [dict(name=name, tier="secondary", altitude_hint_m=120) for name in ("A", "B")]
            project = Project.model_validate(raw)
            rows = landmark_rows(project, [])
            self.assertEqual([row["enabled"] for row in rows], [False, False])
            unchanged = apply_landmark_rows(project, rows, [])
            self.assertEqual(unchanged.landmarks, project.landmarks)
            self.assertFalse(unchanged.poster.show_secondary)
            rows[0]["enabled"] = True
            updated = apply_landmark_rows(project, rows, [])
            self.assertTrue(updated.poster.show_secondary)
            self.assertEqual([point.enabled for point in updated.landmarks.peaks], [True, False])

    def test_online_geocoder_finds_station_and_city_with_bounded_query_and_persistent_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            raw = small_project(base).model_dump()
            raw["data"]["user_agent"] = "panoPy-test (contact@example.com)"
            project = Project.model_validate(raw)
            payload = [
                dict(osm_type="way", osm_id=42, lat="0.49", lon="0.5", name="Station",
                     category="leisure", type="winter_sports", extratags={"ele": "120"}),
                dict(osm_type="node", osm_id=43, lat="0.49", lon="0.501", name="Village",
                     category="place", type="village"),
                dict(osm_type="node", osm_id=44, lat="0.51", lon="0.5", name="Hors cadre",
                     category="place", type="town"),
            ]
            with patch("panopy.guide.Session") as session, patch("panopy.guide.sleep"):
                response = session.return_value.__enter__.return_value.get.return_value
                response.status_code = 200
                response.json.return_value = payload
                points = search_online(project, "Station")
                self.assertEqual({p.osm_id for p in points}, {"way/42", "node/43"})
                self.assertEqual(next(p.kind for p in points if p.osm_id == "way/42"), "ski")
                call = session.return_value.__enter__.return_value.get.call_args
                self.assertEqual(call.args[0], project.data.geocoder_url)
                self.assertEqual(call.kwargs["params"]["bounded"], 1)
                self.assertIn("viewbox", call.kwargs["params"])
            station = next(p for p in points if p.kind == "ski")
            selected = select_candidate(project, station, "primary")
            self.assertEqual(selected.landmarks.fixed[0].tier, "ski")
            self.assertEqual(selected.landmarks.fixed[0].alt_m, 120)
            reopened = load_project(save_project(selected, base / "selected.yaml"))
            self.assertEqual(local_search(reopened, "Village")[0][0].osm_id, "node/43")
            moved = reframe(project, 90, 20, 2)
            with self.assertRaisesRegex(ValueError, "hors du cadrage"):
                select_candidate(moved, station, "primary")

    def test_geocoder_retries_only_transient_failures_and_reports_exhaustion(self):
        with tempfile.TemporaryDirectory() as directory:
            raw = small_project(Path(directory)).model_dump()
            raw["data"]["user_agent"] = "panoPy-test (contact@example.com)"
            project = Project.model_validate(raw)
            bad, good = requests.Response(), requests.Response()
            bad.status_code, good.status_code = 502, 200
            good._content = b"[]"
            with patch("panopy.guide.Session") as session, patch("panopy.guide.sleep"):
                get = session.return_value.__enter__.return_value.get
                get.side_effect = [bad, good]
                self.assertEqual(search_online(project, "Test"), [])
                self.assertEqual(get.call_count, 2)
                get.reset_mock()
                get.side_effect = requests.exceptions.ReadTimeout("delai expire")
                with self.assertRaisesRegex(requests.RequestException, "deux tentatives"):
                    search_online(project, "Test")
                self.assertEqual(get.call_count, 2)
                get.reset_mock()
                get.side_effect = requests.exceptions.SSLError("certificat")
                with self.assertRaises(requests.exceptions.SSLError):
                    search_online(project, "Test")
                self.assertEqual(get.call_count, 1)
                get.reset_mock()
                get.side_effect = [bad, bad]
                with self.assertRaisesRegex(requests.HTTPError, "HTTP 502"):
                    search_online(project, "Test")
                self.assertEqual(get.call_count, 2)
                get.reset_mock()
                limited = requests.Response()
                limited.status_code = 429
                get.side_effect = [limited]
                with self.assertRaisesRegex(requests.HTTPError, "HTTP 429"):
                    search_online(project, "Test")
                self.assertEqual(get.call_count, 1)

    def test_geocoder_rejects_malformed_names_and_coordinates(self):
        valid = dict(osm_type="node", osm_id=1, lat="0.49", lon="0.5", name="Village",
                     category="place", type="village")
        for change in ({"display_name": 4}, {"name": 4}, {"lat": True}, {"extratags": {"ele": 120}},
                       {"lon": "invalid"}, {"osm_id": None}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                geocoder_elements([dict(valid, **change)])

    def test_local_database_includes_unnamed_objects_coordinates_and_outside_view(self):
        with tempfile.TemporaryDirectory() as directory:
            project = small_project(Path(directory))
            project.data.near_file.write_text(json.dumps({"elements": [
                dict(type="way", id=8, center={"lat": 0.49, "lon": 0.5}, tags={"amenity": "place_of_worship"}),
                dict(type="node", id=9, lat=0.51, lon=0.5, tags={"man_made": "water_tower"}),
            ]}), encoding="utf-8")
            self.assertEqual(local_search(project)[0], [])
            points, _ = local_search(project, include_unnamed=True, within_view=False)
            self.assertEqual(len(points), 2)
            self.assertEqual({p.osm_id for p in points if p.in_view}, {"way/8"})
            point = next(p for p in points if p.in_view)
            self.assertIn("way/8", point.name)
            from dataclasses import replace
            selected = select_candidate(project, replace(point, name="Ma tour locale"), "primary")
            self.assertEqual(selected.landmarks.near[0].lat, 0.49)
            reopened = load_project(save_project(selected, Path(directory) / "selection.yaml"))
            self.assertEqual(reopened.landmarks.near[0].name, "Ma tour locale")

    def test_visibility_examines_more_than_thirty_summits_and_fills_unknown_altitude(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(StringIO()):
            project = small_project(Path(directory))
            points = [Candidate(f"node/{i}", f"Pic {i}", "sommet", 0.49, 0.5, None, 0, 180, 1100) for i in range(35)]
            progress = []
            result = estimate_visibility(project, points, lambda done, total: progress.append((done, total)))
            self.assertEqual(len(result), 35)
            self.assertEqual(progress[-1], (35, 35))
            self.assertTrue(all(p.altitude is not None and p.altitude_source == "MNT" for p, _ in result))
            raw = project.model_dump()
            raw["landmarks"]["peaks"] = [dict(name="Pic 0", tier="primary", altitude_hint_m=None,
                                              osm_id="node/0", lat=0.49, lon=0.5)]
            project = Project.model_validate(raw)
            selected = selected_peak_positions(project, points, [])
            rows = candidate_rows(result, selected)
            self.assertEqual(rows[0]["nearest"], "Pic 0")
            self.assertAlmostEqual(rows[0]["gap"], 0)


if __name__ == "__main__":
    unittest.main()
