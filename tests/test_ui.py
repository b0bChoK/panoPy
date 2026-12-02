import importlib.util
from pathlib import Path
import tempfile
import unittest

from tests.test_workflow import small_project

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(all(importlib.util.find_spec(p) for p in ("streamlit", "pandas")),
                     "Installer l'option [ui] pour tester l'interface")
class InterfaceTests(unittest.TestCase):
    def test_apply_preview_save_and_reload_without_editing_original(self):
        from streamlit.testing.v1 import AppTest
        from panopy.config import load_project
        from panopy.workspace import save_project
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            project = small_project(base)
            source = save_project(project, base / "project.yaml")
            original = source.read_bytes()
            app = AppTest.from_file(str(ROOT / "src" / "panopy" / "ui.py"), default_timeout=30)
            app.session_state["project"] = project
            app.session_state["project_file"] = source
            app.run()
            self.assertFalse(app.exception, str(app.exception))
            app.text_input(key="editor_0.poster.title").set_value("AUTRE TITRE")
            next(b for b in app.button if b.label == "Appliquer les reglages").click().run()
            self.assertFalse(app.exception, str(app.exception))
            self.assertEqual(app.session_state["project"].poster.title, "AUTRE TITRE")
            app.button(key="generate_preview").click().run()
            self.assertFalse(app.exception, str(app.exception))
            self.assertEqual(len(app.session_state["history"]), 1)
            self.assertFalse(app.button(key="export_final").disabled)
            self.assertFalse(list((base / "out").glob("*.pdf")))
            next(w for w in app.multiselect if w.label == "Fichiers finaux").set_value(["png"]).run()
            app.button(key="export_final").click().run()
            self.assertFalse(app.exception, str(app.exception))
            self.assertEqual(list(app.session_state["exports"]), ["pyrenees_poster_60x20_day.png"])
            self.assertTrue((base / "out" / "pyrenees_poster_60x20_day.png").is_file())
            self.assertFalse(list((base / "out").glob("*.svg")))
            next(b for b in app.button if b.label == "Enregistrer les reglages").click().run()
            self.assertFalse(app.exception, str(app.exception))
            self.assertEqual(load_project(base / "edition.yaml").poster.title, "AUTRE TITRE")
            self.assertEqual(source.read_bytes(), original)
            app.number_input(key="editor_1.observer.alt_m").set_value(95)
            next(b for b in app.button if b.label == "Appliquer les reglages").click().run()
            self.assertTrue(app.button(key="export_final").disabled)
            self.assertTrue(any("ne correspond plus" in w.value for w in app.warning))
            app.button(key="generate_preview").click().run()
            self.assertEqual(len(app.session_state["history"]), 2)
            self.assertTrue(any(e.label == "Comparer deux variantes" for e in app.expander))

    def test_numeric_rows_can_be_added_to_empty_landmark_tables(self):
        from streamlit.testing.v1 import AppTest
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            app = AppTest.from_file(str(ROOT / "src" / "panopy" / "ui.py"), default_timeout=30)
            app.session_state["project"] = small_project(base)
            app.session_state["project_file"] = base / "project.yaml"
            app.run()
            app.session_state["landmarks_0_fixed"] = {
                "edited_rows": {}, "deleted_rows": [],
                "added_rows": [{"name": "Nouveau site", "lat": 0.49, "lon": 0.51, "alt_m": 120.5, "tier": "site"}],
            }
            next(b for b in app.button if b.label == "Appliquer les reglages").click().run()
            self.assertFalse(app.exception, str(app.exception))
            self.assertFalse(app.error, str(app.error))
            self.assertEqual(app.session_state["project"].landmarks.fixed[0].alt_m, 120.5)

    def test_invalid_configuration_remains_visible_and_does_not_apply(self):
        from streamlit.testing.v1 import AppTest
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            app = AppTest.from_file(str(ROOT / "src" / "panopy" / "ui.py"), default_timeout=30)
            app.session_state["project"] = small_project(base)
            app.session_state["project_file"] = base / "project.yaml"
            app.run()
            app.number_input(key="editor_0.observer.az_end").set_value(100)
            next(b for b in app.button if b.label == "Appliquer les reglages").click().run()
            self.assertFalse(app.exception, str(app.exception))
            self.assertTrue(app.error)
            self.assertEqual(app.session_state["project"].observer.az_end, 210)


if __name__ == "__main__":
    unittest.main()
