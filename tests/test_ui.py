import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests.test_workflow import small_project

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(all(importlib.util.find_spec(p) for p in ("streamlit", "pandas")),
                     "Installer l'option [ui] pour tester l'interface")
class InterfaceTests(unittest.TestCase):
    def app(self, project, source):
        from streamlit.testing.v1 import AppTest
        app = AppTest.from_file(str(ROOT / "src" / "panopy" / "ui.py"), default_timeout=30)
        app.session_state["project"] = project
        app.session_state["project_file"] = source
        app.session_state["home"] = False
        return app.run()

    def test_existing_project_style_preview_save_and_reload(self):
        from panopy.config import load_project
        from panopy.workspace import save_project
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            project = small_project(base)
            source = save_project(project, base / "project.yaml")
            original = source.read_bytes()
            app = self.app(project, source)
            self.assertFalse(app.exception, str(app.exception))
            app.radio(key="step").set_value("Ambiance et texte").run()
            app.selectbox(key="style_theme").set_value("night").run()
            before_sample = app.session_state["style_sample"]["png"]
            next(w for w in app.text_input if w.label == "Titre du poster").set_value("AUTRE TITRE").run()
            self.assertEqual(app.session_state["project"].poster.title, "AUTRE TITRE")
            self.assertNotEqual(app.session_state["style_sample"]["png"], before_sample)
            app.radio(key="step").set_value("Aperçu et export").run()
            self.assertEqual(app.selectbox(key="preview_theme").value, "night")
            app.button(key="generate_preview").click().run()
            self.assertFalse(app.exception, str(app.exception))
            self.assertFalse(app.button(key="export_final").disabled)
            next(b for b in app.button if b.label == "Enregistrer les réglages").click().run()
            self.assertEqual(load_project(base / "edition.yaml").poster.title, "AUTRE TITRE")
            self.assertEqual(source.read_bytes(), original)
            app.radio(key="step").set_value("Point de vue et cadrage").run()
            next(w for w in app.number_input if w.label == "Altitude de l'œil (m)").set_value(95).run()
            app.radio(key="step").set_value("Aperçu et export").run()
            self.assertTrue(app.button(key="export_final").disabled)

    def test_diagnostics_remain_visible_on_cached_preview_and_immediately_after_export(self):
        from panopy.config import Project
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            raw = small_project(base).model_dump()
            raw["landmarks"]["peaks"] = [dict(name="Masque volontaire", tier="primary",
                                              altitude_hint_m=None, enabled=False)]
            raw["execution"]["formats"] = ["png"]
            app = self.app(Project.model_validate(raw), base / "project.yaml")
            app.radio(key="step").set_value("Aperçu et export").run()
            app.button(key="generate_preview").click().run()
            app.button(key="generate_preview").click().run()
            self.assertFalse(app.exception, str(app.exception))
            self.assertIn("désactivé dans le projet", app.code[0].value)
            self.assertIn("Cache preparation : reutilise", app.code[0].value)
            app.button(key="export_final").click().run()
            self.assertFalse(app.exception, str(app.exception))
            self.assertEqual(app.code[0].value, app.session_state["last_log"].rstrip("\n"))
            self.assertIn("désactivé dans le projet", app.code[0].value)

    def test_creation_has_distinct_resources_and_does_not_overwrite(self):
        from streamlit.testing.v1 import AppTest
        from panopy.config import load_project
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            project = small_project(base)
            app = AppTest.from_file(str(ROOT / "src" / "panopy" / "ui.py"), default_timeout=30)
            app.session_state["project"] = project
            app.session_state["project_file"] = base / "source.yaml"
            app.run()
            target = base / "autre" / "project.yaml"
            next(w for w in app.text_input if w.label == "Fichier du nouveau projet").set_value(str(target))
            next(w for w in app.text_input if w.label == "Nom du lieu").set_value("Autre vue")
            next(b for b in app.button if b.label == "Créer mon projet").click().run()
            self.assertFalse(app.exception, str(app.exception))
            created = load_project(target)
            self.assertEqual(created.observer.place_name, "Autre vue")
            self.assertNotEqual(created.data.peaks_file, project.data.peaks_file)
            self.assertEqual(created.poster.max_auto, 0)
            self.assertEqual(created.landmarks.peaks, [])

    def test_search_select_and_remove_landmark(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            project = small_project(base)
            project.data.peaks_file.write_text(json.dumps({"elements": [
                {"type": "node", "id": 12, "lat": 0.49, "lon": 0.5,
                 "tags": {"name": "Pic Test", "natural": "peak", "ele": "120"}}
            ]}), encoding="utf-8")
            app = self.app(project, base / "project.yaml")
            app.radio(key="step").set_value("Sommets et lieux").run()
            next(w for w in app.text_input if w.label == "Nom d'un sommet ou d'un lieu").set_value("Test")
            next(b for b in app.button if b.label == "Rechercher").click().run()
            self.assertEqual(len(app.session_state["guided_candidates"]), 1)
            next(b for b in app.button if b.label == "Ajouter cet élément au poster").click().run()
            self.assertFalse(app.exception, str(app.exception))
            self.assertEqual(app.session_state["project"].landmarks.peaks[0].osm_id, "node/12")
            self.assertTrue(app.session_state["project"].landmarks.peaks[0].force_display)
            self.assertEqual(len(app.session_state["guided_candidates"]), 1)
            before = app.session_state["project"]
            app.radio(key="step").set_value("Avancé").run()
            next(b for b in app.button if b.label == "Appliquer les reglages").click().run()
            self.assertFalse(app.exception, str(app.exception))
            self.assertFalse(app.error, str(app.error))
            self.assertEqual(app.session_state["project"], before)
            app.radio(key="step").set_value("Sommets et lieux").run()
            self.assertEqual(app.dataframe[0].value["name"].tolist(), ["Pic Test"])

    def test_invalid_framing_keeps_existing_project(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            project = small_project(base)
            app = self.app(project, base / "project.yaml")
            next(w for w in app.number_input if w.label == "Direction centrale du regard (°)").set_value(0.0).run()
            self.assertTrue(app.error)
            self.assertEqual(app.session_state["project"], project)

    def test_auto_peak_from_preview_can_be_hidden_individually(self):
        from panopy.config import Project
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            project = small_project(base)
            project.data.peaks_file.write_text(json.dumps({"elements": [
                {"type": "node", "id": 12, "lat": 0.49, "lon": 0.5,
                 "tags": {"name": "Pic Test", "natural": "peak", "ele": "100"}}
            ]}), encoding="utf-8")
            raw = project.model_dump()
            raw["poster"].update(max_auto=1, hidden_policy="keep")
            raw["execution"]["use_cache"] = False
            app = self.app(Project.model_validate(raw), base / "project.yaml")
            app.radio(key="step").set_value("Aperçu et export").run()
            crest = {"az": 180.0, "lat": 0.49, "lon": 0.5, "alt": 100.0, "dist": 1100.0}
            with patch("panopy.geometry.Geometry.crest_candidates", return_value=[crest]):
                app.button(key="generate_preview").click().run()
            app.radio(key="step").set_value("Sommets et lieux").run()
            table = app.dataframe[0].value
            self.assertEqual(table["name"].tolist(), ["Pic Test"])
            self.assertEqual(table["source"].tolist(), ["Automatique"])
            from panopy.guide import apply_landmark_rows, landmark_rows
            details = app.session_state["history"][-1]["landmark_details"]
            rows = landmark_rows(app.session_state["project"], details)
            rows[0]["enabled"] = False
            hidden = apply_landmark_rows(app.session_state["project"], rows, details)
            self.assertEqual(hidden.landmarks.excluded_peaks, ["Pic Test"])

    def test_style_sample_and_viewpoint_are_live_without_osm_or_terrain_reads(self):
        from panopy.terrain import LocalTerrain
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            project = small_project(base)
            project.data.peaks_file.unlink()
            project.data.near_file.unlink()
            app = self.app(project, base / "project.yaml")
            with patch.object(LocalTerrain, "_load", side_effect=AssertionError("Pas de lecture MNT")):
                next(w for w in app.number_input if w.label == "Direction centrale du regard (°)").set_value(190.0).run()
                self.assertEqual(app.session_state["project"].observer.az_start, 160.0)
                app.radio(key="step").set_value("Ambiance et texte").run()
                next(w for w in app.checkbox if w.label == "Sous-titre automatique depuis le nom du lieu").uncheck().run()
                next(w for w in app.text_input if w.label == "Sous-titre personnalisé").set_value("Ma vue").run()
            self.assertFalse(app.exception, str(app.exception))
            self.assertFalse(app.error, str(app.error))
            self.assertEqual(app.session_state["project"].poster.subtitle, "Ma vue")
            self.assertTrue(app.session_state["style_sample"]["png"])
            app.radio(key="step").set_value("Point de vue et cadrage").run()
            app.button(key="framing_relief").click().run()
            self.assertFalse(app.exception, str(app.exception))
            self.assertTrue(app.session_state["relief_preview"]["png"])

    def test_search_local_then_online_only_on_submit_and_retains_local_on_error(self):
        import requests
        from panopy.guide import Candidate
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            project = small_project(base)
            project.data.peaks_file.write_text(json.dumps({"elements": [
                {"type": "node", "id": 12, "lat": 0.49, "lon": 0.5,
                 "tags": {"name": "Pic Test", "natural": "peak", "ele": "120"}}
            ]}), encoding="utf-8")
            app = self.app(project, base / "project.yaml")
            app.radio(key="step").set_value("Sommets et lieux").run()
            with patch("panopy.guide.search_online") as remote:
                app.checkbox(key="allow_online").check().run()
                app.text_input(key="landmark_query").set_value("Test").run()
                remote.assert_not_called()
                next(b for b in app.button if b.label == "Rechercher").click().run()
                remote.assert_not_called()
                remote.side_effect = requests.exceptions.ConnectionError("hors ligne")
                next(b for b in app.button if b.label == "Compléter les résultats en ligne").click().run()
                self.assertEqual(len(app.session_state["guided_candidates"]), 1)
                self.assertTrue(app.error)
            with patch("panopy.guide.search_online", return_value=[
                Candidate("node/42", "Tour", "lieu", 0.49, 0.5, 120, 20, 180, 1100)
            ]) as remote:
                app.session_state["last_online_request"] = -100
                app.text_input(key="landmark_query").set_value("Tour").run()
                next(b for b in app.button if b.label == "Rechercher").click().run()
                self.assertEqual(app.session_state["guided_candidates"][0][0].osm_id, "node/42")
                next(b for b in app.button if b.label == "Rechercher").click().run()
                remote.assert_called_once()

    def test_named_advanced_editors_and_custom_format(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            app = self.app(small_project(base), base / "project.yaml")
            app.radio(key="step").set_value("Avancé").run()
            labels = [e.label for e in app.expander]
            self.assertTrue({"Jour", "Nuit", "60x20", "60x30", "Sommets principaux",
                             "Sommets secondaires", "Sommets automatiques"} <= set(labels))
            self.assertFalse({"Theme", "Format", "LabelStyle"} & set(labels))
            app.radio(key="step").set_value("Ambiance et texte").run()
            next(w for w in app.text_input if w.label == "Nom du nouveau format").set_value("Mon poster")
            next(b for b in app.button if b.label == "Dupliquer ce format").click().run()
            self.assertFalse(app.exception, str(app.exception))
            self.assertIn("Mon poster", app.session_state["project"].formats)
            self.assertEqual(app.selectbox(key="active_format").value, "Mon poster")

    def test_unnamed_local_object_has_coordinates_and_an_offline_map_action(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            project = small_project(base)
            project.data.near_file.write_text(json.dumps({"elements": [
                dict(type="way", id=8, center={"lat": 0.49, "lon": 0.5}, tags={"amenity": "place_of_worship"})
            ]}), encoding="utf-8")
            app = self.app(project, base / "project.yaml")
            app.radio(key="step").set_value("Sommets et lieux").run()
            frame = app.dataframe[0].value
            self.assertEqual(frame["lat"].tolist(), [0.49])
            self.assertEqual(frame["lon"].tolist(), [0.5])
            self.assertIn("way/8", frame["name"][0])
            app.button(key="local_map").click().run()
            self.assertEqual(app.session_state["local_map_point"].osm_id, "way/8")
            self.assertFalse(app.checkbox(key="local_map_view_basemap").value)
            self.assertFalse(app.exception, str(app.exception))

    def test_visible_summits_button_examines_entire_catalog_and_shows_altitudes_and_gaps(self):
        from panopy.guide import select_candidate, local_candidates
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            project = small_project(base)
            project.data.peaks_file.write_text(json.dumps({"elements": [
                dict(type="node", id=i, lat=0.49, lon=0.5 + i * 0.00001,
                     tags={"name": f"Pic {i}", "natural": "peak", "ele": "120"})
                for i in range(40)
            ]}), encoding="utf-8")
            project = select_candidate(project, local_candidates(project)[0], "primary")
            app = self.app(project, base / "project.yaml")
            app.radio(key="step").set_value("Sommets et lieux").run()
            with patch("panopy.guide.estimate_visibility", side_effect=lambda project, points, progress:
                       [(point, True) for point in points]) as estimate:
                next(b for b in app.button if b.label == "Proposer des sommets visibles").click().run()
                self.assertEqual(len(estimate.call_args.args[1]), 40)
            self.assertFalse(app.exception, str(app.exception))
            frame = next(d.value for d in app.dataframe if len(d.value) == 40 and "visibility" in d.value
                         and set(d.value["visibility"]) == {"Visible (estime)"})
            self.assertEqual(frame["altitude"].tolist(), [120] * 40)
            self.assertTrue(frame["gap"].notna().all())


if __name__ == "__main__":
    unittest.main()
