from pathlib import Path
import tempfile
import unittest

import numpy as np
import rasterio
from rasterio.transform import from_origin

from panopy.terrain import LocalTerrain, TerrainError


def write_tile(directory: Path, values: np.ndarray, name="tile.tif", origin=(0, 1), nodata=-9999):
    directory.mkdir(parents=True, exist_ok=True)
    with rasterio.open(directory / name, "w", driver="GTiff", height=values.shape[0], width=values.shape[1],
                       count=1, dtype="float32", crs="EPSG:4326",
                       transform=from_origin(*origin, 0.1, 0.1), nodata=nodata) as dst:
        dst.write(values.astype(np.float32), 1)


class TerrainTests(unittest.TestCase):
    def test_interpolation_is_preserved_including_valid_sea_level(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            write_tile(path, np.array([[0, 20], [40, 60]]))
            with LocalTerrain(path) as terrain:
                np.testing.assert_allclose(terrain.elevations([(0.95, 0.05), (0.9, 0.1)]),
                                           [0, 30], rtol=0, atol=1e-10)
                with self.assertRaisesRegex(TerrainError, "hors couverture"):
                    terrain.elevations([(0.9, -0.5)])

    def test_nodata_and_missing_tile_holes_are_not_reported_as_real_altitudes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            values = np.ones((10, 10)) * 100
            values[4, 4] = -9999
            write_tile(path, values)
            write_tile(path, np.ones((10, 10)) * 300, name="east.tif", origin=(2, 1))
            with LocalTerrain(path) as terrain:
                with self.assertRaisesRegex(TerrainError, "sans donnee"):
                    terrain.elevations([(0.55, 0.45)])
                with self.assertRaisesRegex(TerrainError, "sans donnee"):
                    terrain.elevations([(0.55, 0.3500000001)])
                with self.assertRaisesRegex(TerrainError, "sans donnee"):
                    terrain.elevations([(0.5, 1.5)])

    def test_projects_have_independent_mosaics_in_one_process(self):
        with tempfile.TemporaryDirectory() as directory:
            a, b = Path(directory) / "a", Path(directory) / "b"
            write_tile(a, np.ones((2, 2)) * 100)
            write_tile(b, np.ones((2, 2)) * 900)
            with LocalTerrain(a) as first, LocalTerrain(b) as second:
                self.assertEqual(first.elevations([(0.95, 0.05)]), [100])
                self.assertEqual(second.elevations([(0.95, 0.05)]), [900])
                self.assertEqual(first.elevations([(0.95, 0.05)]), [100])


if __name__ == "__main__":
    unittest.main()
