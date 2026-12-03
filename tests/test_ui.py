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
            next(w for w in app.text_input if w.label == "Titre du poster").set_value("AUTRE TITRE")
            next(b for b in app.button if b.label == "Appliquer l'ambiance et le texte").click().run()
            self.assertEqual(app.session_state["project"].poster.title, "AUTRE TITRE")
            app.radio(key="step").set_value("Aperçu et export").run()
            self.assertEqual(app.selectbox(key="preview_theme").value, "night")
            app.button(key="generate_preview").click().run()
            self.assertFalse(app.exception, str(app.exception))
            self.assertFalse(app.button(key="export_final").disabled)
            next(b for b in app.button if b.label == "Enregistrer les réglages").click().run()
            self.assertEqual(load_project(base / "edition.yaml").poster.title, "AUTRE TITRE")
            self.assertEqual(source.read_bytes(), original)
            app.radio(key="step").set_value("Point de vue").run()
            next(w for w in app.number_input if w.label == "Altitude de l'œil (m)").set_value(95)
            next(b for b in app.button if b.label == "Appliquer le point de vue").click().run()
            app.radio(key="step").set_value("Aperçu et export").run()
            self.assertTrue(app.button(key="export_final").disabled)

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
            next(b for b in app.button if b.label == "Rechercher localement").click().run()
            self.assertEqual(len(app.session_state["guided_candidates"]), 1)
            next(b for b in app.button if b.label == "Ajouter cet élément au poster").click().run()
            self.assertFalse(app.exception, str(app.exception))
            self.assertEqual(app.session_state["project"].landmarks.peaks[0].osm_id, "node/12")
            self.assertTrue(app.session_state["project"].landmarks.peaks[0].force_display)
            before = app.session_state["project"]
            app.radio(key="step").set_value("Avancé").run()
            next(b for b in app.button if b.label == "Appliquer les reglages").click().run()
            self.assertFalse(app.exception, str(app.exception))
            self.assertFalse(app.error, str(app.error))
            self.assertEqual(app.session_state["project"], before)
            app.radio(key="step").set_value("Sommets et lieux").run()
            next(b for b in app.button if b.label == "Retirer cet élément").click().run()
            self.assertEqual(app.session_state["project"].landmarks.peaks, [])
            self.assertEqual(app.session_state["project"].landmarks.excluded_peaks, ["Pic Test"])

    def test_invalid_framing_keeps_existing_project(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            project = small_project(base)
            app = self.app(project, base / "project.yaml")
            app.radio(key="step").set_value("Cadrage et données").run()
            next(w for w in app.number_input if w.label == "Direction centrale du regard (°)").set_value(0.0)
            next(b for b in app.button if b.label == "Appliquer le cadrage").click().run()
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
            next(b for b in app.button if b.label == "Masquer ce sommet automatique").click().run()
            self.assertEqual(app.session_state["project"].landmarks.excluded_peaks, ["Pic Test"])


if __name__ == "__main__":
    unittest.main()
