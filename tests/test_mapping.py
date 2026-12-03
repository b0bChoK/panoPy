import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote

from panopy.guide import Candidate
from panopy.terrain import LocalTerrain
from tests.test_workflow import small_project


@unittest.skipUnless(importlib.util.find_spec("pydeck"), "Installer [ui] pour tester la carte")
class MappingTests(unittest.TestCase):
    def test_sector_map_has_correct_lon_lat_order_and_no_network_dependency(self):
        from panopy.mapping import map_deck
        with tempfile.TemporaryDirectory() as directory:
            project = small_project(Path(directory))
            with patch.object(LocalTerrain, "_load", side_effect=AssertionError("Pas de MNT")):
                deck = json.loads(map_deck(project).to_json())
            self.assertTrue(deck["mapStyle"].startswith("data:application/json,"))
            style = json.loads(unquote(deck["mapStyle"].partition(",")[2]))
            self.assertEqual(style["sources"], {})
            self.assertEqual(style["layers"][0]["type"], "background")
            self.assertNotIn("https://", json.dumps(deck))
            self.assertNotIn("mapboxKey", deck)
            polygon = deck["layers"][0]["data"][0]["polygon"]
            self.assertEqual(polygon[0], [project.observer.lon, project.observer.lat])
            self.assertEqual(polygon[-1], polygon[0])
            self.assertLess(polygon[len(polygon) // 2][1], project.observer.lat)
            self.assertEqual(len(deck["layers"][1]["data"]), 3)

    def test_selected_marker_and_optional_online_basemap(self):
        from panopy.mapping import map_deck
        with tempfile.TemporaryDirectory() as directory:
            project = small_project(Path(directory))
            point = Candidate("node/9", "Tour", "lieu", 0.49, 0.501, None, 0, 180, 1100)
            deck = json.loads(map_deck(project, point, basemap=True).to_json())
            self.assertEqual(deck["mapProvider"], "carto")
            self.assertTrue(deck["mapStyle"].startswith("https://"))
            marker = deck["layers"][-1]["data"][0]
            self.assertEqual(marker["position"], [0.501, 0.49])
            self.assertEqual(deck["initialViewState"]["latitude"], 0.49)
            self.assertNotIn("mapboxKey", deck)
