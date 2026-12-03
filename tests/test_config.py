from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from pydantic import ValidationError
import yaml

from panopy.cli import apply_overrides, parser
from panopy.config import load_project, Project, read_yaml

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "projects" / "cintegabelle" / "project.yaml"


class ConfigurationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = load_project(PROJECT)

    def test_snapshot_is_self_contained_and_paths_are_cwd_independent(self):
        with tempfile.TemporaryDirectory() as directory:
            snapshot = Path(directory) / "effective.yaml"
            snapshot.write_text(yaml.safe_dump(self.project.model_dump(mode="json")), encoding="utf-8")
            self.assertEqual(load_project(snapshot), self.project)
            self.assertEqual(self.project.data.near_file, PROJECT.parent / "data" / "near_osm.json")

    def test_yaml_migration_preserves_all_legacy_configuration(self):
        expected = json.loads((ROOT / "tests" / "fixtures" / "legacy_config.json").read_text(encoding="utf-8"))
        p = self.project
        poster = p.poster.model_dump(exclude={"subtitle", "subtitle_coordinates", "subtitle_altitude"})
        poster.update(peaks_file=p.data.peaks_file.name, near_file=p.data.near_file.name)
        themes = {k: v.model_dump(exclude_none=True) for k, v in p.themes.items()}
        for theme in themes.values():
            theme.pop("stars_seed")
            theme.pop("grain_seed")
        expected["NEAR_POIS"] = [{"h_m": 0.0, "ridge": False, **poi} for poi in expected["NEAR_POIS"]]
        actual = {
            "OBS": p.observer.model_dump(),
            "SECTORS": [[s.name, s.az_min, s.az_max, s.position] for s in p.landmarks.sectors],
            "PEAKS": [[s.name, s.tier, s.altitude_hint_m] for s in p.landmarks.peaks],
            "NUDGE_DEG": p.landmarks.nudge_deg,
            "FIXED": [[s.name, s.lat, s.lon, s.alt_m, s.tier] for s in p.landmarks.fixed],
            "NEAR_POIS": [s.model_dump(exclude_none=True, exclude={"enabled"}) for s in p.landmarks.near],
            "POSTER": poster,
            "PRESETS": {k: v.model_dump() for k, v in p.formats.items()},
            "THEMES": themes,
            "STYLE": {k: v.model_dump() for k, v in p.typography.labels.items()},
            "MARKERS": p.typography.markers,
        }
        self.assertEqual(json.loads(json.dumps(actual)), expected)

    def test_rejects_unknown_nested_parameter_and_invalid_strata(self):
        for key, value in (("smooth_degrees", 0.2), ("layer_edges_km", [0, 20, 10, 165])):
            with self.subTest(key=key):
                raw = deepcopy(self.project.model_dump())
                raw["poster"][key] = value
                with self.assertRaises(ValidationError):
                    Project.model_validate(raw)

    def test_rejects_incomplete_location_and_uncovered_distance(self):
        for section, key, value in (
            ("observer", "max_dist_m", 200000),
            ("observer", "az_end", 100),
        ):
            with self.subTest(key=key):
                raw = deepcopy(self.project.model_dump())
                raw[section][key] = value
                with self.assertRaises(ValidationError):
                    Project.model_validate(raw)
        raw = deepcopy(self.project.model_dump())
        raw["landmarks"]["near"] = [{"name": "Incomplet", "lat": 43.0}]
        with self.assertRaises(ValidationError):
            Project.model_validate(raw)

    def test_duplicate_yaml_keys_fail_instead_of_overwriting(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "duplicate.yaml"
            path.write_text("observer:\n  lat: 43\n  lat: 44\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "dupliquee"):
                read_yaml(path)

    def test_cli_changes_only_explicit_options_and_checks_selections(self):
        ap = parser()
        original = self.project.model_dump()
        args = ap.parse_args(["--preset", "all", "--theme", "night", "--preview",
                              "--cartouche", "on", "--dpi", "150"])
        updated = apply_overrides(self.project, args)
        self.assertEqual(updated.execution.presets, list(self.project.formats))
        self.assertEqual(updated.execution.themes, ["night"])
        self.assertTrue(updated.execution.preview)
        self.assertEqual(updated.execution.cartouche, "on")
        self.assertEqual(updated.execution.dpi, 150)
        self.assertEqual(self.project.model_dump(), original)
        self.assertEqual(apply_overrides(self.project, ap.parse_args([])), self.project)
        with self.assertRaises(ValidationError):
            apply_overrides(self.project, ap.parse_args(["--theme", "typo"]))
        with self.assertRaises(ValidationError):
            apply_overrides(self.project, ap.parse_args(["--dpi", "0"]))

    def test_new_view_does_not_change_original_project(self):
        raw = self.project.model_dump()
        raw["observer"].update(lat=42.5, lon=1.2, place_name="Autre vue")
        other = Project.model_validate(raw)
        self.assertNotEqual(other.observer, self.project.observer)
        self.assertEqual(other.themes, self.project.themes)


if __name__ == "__main__":
    unittest.main()
