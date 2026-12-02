import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, patch

from panopy.config import load_project, Project
from panopy.data import _download_osm, _download_tile, fetch_data, required_tiles, tile_name
from panopy.osm import load_osm

from tests.test_terrain import write_tile
import numpy as np

ROOT = Path(__file__).resolve().parents[1]


class DataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = load_project(ROOT / "projects" / "cintegabelle" / "project.yaml")

    def test_tile_planning_includes_western_extension_but_not_full_rectangle(self):
        tiles = required_tiles(self.project)
        self.assertIn((42, -1), tiles)
        self.assertNotIn((41, -1), tiles)
        self.assertNotIn((43, -1), tiles)
        self.assertIn("W001", tile_name(42, -1))

    def test_missing_and_malformed_osm_raise_explicit_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "osm.json"
            with self.assertRaises(FileNotFoundError):
                load_osm(path)
            for content in ({}, {"elements": [], "remark": "timeout"}, {"elements": [{"id": 1}]}):
                path.write_text(json.dumps(content), encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_osm(path)

    def test_overpass_uses_configured_bbox_and_preserves_existing_file_on_error(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "peaks.json"
            path.write_text('{"elements": []}', encoding="utf-8")
            session = Mock()
            response = session.post.return_value
            response.json.return_value = {"elements": [], "remark": "runtime timeout"}
            with self.assertRaisesRegex(ValueError, "timeout"):
                _download_osm(session, self.project, "peaks", path)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"elements": []})
            query = session.post.call_args.kwargs["data"]["data"]
            self.assertIn("41.7,0,43.1,3", query)
            response.json.return_value = {"elements": [{"type": "node", "id": 123, "lat": 42.0,
                                                       "lon": 1.0, "tags": {"name": "Sommet"}}]}
            _download_osm(session, self.project, "peaks", path)
            self.assertEqual(load_osm(path)[0]["key"], "node/123")

    def test_invalid_download_does_not_replace_an_existing_dem(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tile.tif"
            write_tile(path.parent, np.ones((2, 2)), name=path.name)
            original = path.read_bytes()
            session = MagicMock()
            response = session.get.return_value.__enter__.return_value
            response.iter_content.return_value = [b"not a GeoTIFF"]
            from rasterio.errors import RasterioError
            with self.assertRaises(RasterioError):
                _download_tile(session, path, "https://example.invalid/tile")
            self.assertEqual(path.read_bytes(), original)
            self.assertFalse(path.with_suffix(".tif.part").exists())

    def test_placeholder_contact_blocks_network_before_fetch(self):
        with tempfile.TemporaryDirectory() as directory:
            raw = self.project.model_dump()
            raw["data"]["peaks_file"] = Path(directory) / "absent.json"
            project = Project.model_validate(raw)
            with patch("panopy.data.requests.Session") as session:
                with self.assertRaisesRegex(ValueError, "user_agent"):
                    fetch_data(project, "peaks")
                session.assert_not_called()


if __name__ == "__main__":
    unittest.main()
