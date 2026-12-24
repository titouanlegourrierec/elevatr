# Copyright (c) 2025 Titouan Le Gourrierec
"""Tests of get_elev_points and of the interpolation of grids."""

from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest
from _helpers import TILE_PIXELS, tile_bounds
from pyproj import Transformer
from rasterio.transform import from_origin

import elevatr as elv
from elevatr._points import sample_grid


TO_LONLAT = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)
TRANSFORM = from_origin(0, 4, 1, 1)  # 4 x 4 pixels of 1 x 1, pixel centers at 0.5, 1.5...
PLANE = np.add.outer(10 * np.arange(4), np.arange(4)).astype(float)  # value = 10 * row + col


class TestSampleGrid:
    """Interpolation of a grid at points."""

    def test_bilinear_is_exact_on_a_plane(self) -> None:
        """A plane is interpolated exactly, between and on pixel centers."""
        x, y = np.array([0.5, 1.0, 2.25]), np.array([3.5, 3.0, 1.75])
        expected = 10 * (4 - y - 0.5) + (x - 0.5)
        np.testing.assert_allclose(sample_grid(PLANE, TRANSFORM, x, y, "bilinear"), expected)

    def test_nearest_takes_the_pixel(self) -> None:
        """Nearest takes the value of the pixel containing the point."""
        values = sample_grid(PLANE, TRANSFORM, np.array([0.1, 3.9]), np.array([3.9, 0.1]), "nearest")
        np.testing.assert_array_equal(values, [0, 33])

    def test_points_outside_take_the_edge(self) -> None:
        """Points beyond the edge are clamped to it."""
        values = sample_grid(PLANE, TRANSFORM, np.array([-5.0, 10.0]), np.array([2.5, 2.5]), "bilinear")
        np.testing.assert_allclose(values, [10, 13])

    def test_missing_neighbors_are_ignored(self) -> None:
        """A NaN neighbor is skipped and the other weights rescaled; no valid neighbor gives NaN."""
        data = PLANE.copy()
        data[0, 0] = np.nan
        value = sample_grid(data, TRANSFORM, np.array([1.0]), np.array([3.0]), "bilinear")[0]
        assert value == pytest.approx((1 + 10 + 11) / 3)
        assert np.isnan(sample_grid(data, TRANSFORM, np.array([0.5]), np.array([3.5]), "bilinear")[0])
        data[:] = np.nan
        assert np.isnan(sample_grid(data, TRANSFORM, np.array([1.0]), np.array([3.0]), "bilinear")[0])

    def test_single_pixel_grid(self) -> None:
        """A 1 x 1 grid works."""
        values = sample_grid(np.array([[7.0]]), TRANSFORM, np.array([0.3]), np.array([3.7]), "bilinear")
        assert values[0] == 7


def _pixel_center(zoom: int, x: int, y: int, row: int, col: int) -> tuple[float, float]:
    """Return the longitude and latitude of the center of a pixel of a synthetic tile."""
    west, _, east, north = tile_bounds(zoom, x, y)
    size = (east - west) / TILE_PIXELS
    lon, lat = TO_LONLAT.transform(west + (col + 0.5) * size, north - (row + 0.5) * size)
    return lon, lat


class TestAws:
    """get_elev_points with the AWS Terrain Tiles, with synthetic tiles."""

    def test_values_at_pixel_centers(self, tmp_path: Path, fake_download: list[str]) -> None:
        """At the center of a pixel, both methods return its value."""
        points = [_pixel_center(3, 1, 3, 2, 5), _pixel_center(3, 1, 3, 10, 0)]
        for method in ("bilinear", "nearest"):
            values = elv.get_elev_points(points, 3, method=method, cache_folder=tmp_path, verbose=False)
            # Synthetic tiles hold row * 16 + col + 100 * x.
            np.testing.assert_allclose(values, [2 * 16 + 5 + 100, 10 * 16 + 100], atol=1e-6)
        assert len(fake_download) == 2
        assert not list(tmp_path.glob("geotiff_*"))

    def test_only_needed_tiles_are_downloaded(self, tmp_path: Path, fake_download: list[str]) -> None:
        """Points far apart download one tile each, not their bounding box."""
        elv.get_elev_points([(-120.0, 37.0), (100.0, -30.0)], 8, cache_folder=tmp_path, verbose=False)
        assert len(fake_download) == 2

    def test_default_zoom_is_14(self, fake_download: list[str]) -> None:
        """Without zoom nor resolution, the finest zoom is used."""
        elv.get_elev_points((6.86, 45.83), verbose=False)
        assert "/geotiff/14/" in fake_download[0]

    def test_resolution(self, fake_download: list[str]) -> None:
        """Resolution picks the zoom level, as for rasters."""
        elv.get_elev_points((6.86, 45.83), resolution=1000, verbose=False)
        assert "/geotiff/6/" in fake_download[0]

    def test_nodata_is_nan(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """Pixels without data give NaN."""
        from _helpers import write_tile

        def _download(_session: object, url: str, destination: Path, *, timeout: float) -> Path:  # noqa: ARG001
            return write_tile(destination, 3, 1, 3, value=-32768)

        monkeypatch.setattr("elevatr._download.download_tile", _download)
        values = elv.get_elev_points(_pixel_center(3, 1, 3, 4, 4), 3, cache_folder=tmp_path, verbose=False)
        assert np.isnan(values[0])

    @pytest.mark.parametrize(
        ("kwargs", "error", "match"),
        [
            ({"method": "cubic"}, ValueError, "method must be one of"),
            ({"source": "srtm"}, ValueError, "source must be one of"),
            ({"zoom": 15}, ValueError, "zoom must be"),
            ({"verbose": "yes"}, TypeError, "verbose"),
        ],
    )
    def test_invalid_arguments(
        self, fake_download: list[str], kwargs: dict[str, object], error: type[Exception], match: str
    ) -> None:
        """Invalid arguments fail before downloading."""
        with pytest.raises(error, match=match):
            elv.get_elev_points((6.86, 45.83), **kwargs)  # ty: ignore[invalid-argument-type]
        assert fake_download == []


class TestCopernicus:
    """get_elev_points with the Copernicus DEM, with synthetic local tiles."""

    def test_values_and_sea(self, fake_copernicus: Callable[..., Path]) -> None:
        """Points read their tile; points without tile (sea) are NaN."""
        fake_copernicus(6, 45)
        fake_copernicus(7, 45)
        # Pixel centers are on multiples of 1/12°: row 6 of tile (6, 45) is at latitude 45.5.
        values = elv.get_elev_points(
            [(6.25, 45.5), (7.5, 45.0 + 1 / 12), (-30.0, 45.0)], source="copernicus", verbose=False
        )
        np.testing.assert_allclose(values[:2], [45060 + 6 / 12, 45070 + 11 / 12], atol=1e-4)
        assert np.isnan(values[2])

    def test_zoom_is_rejected(self) -> None:
        """The Copernicus DEM has a fixed resolution."""
        with pytest.raises(ValueError, match="only apply"):
            elv.get_elev_points((6.25, 45.5), 10, source="copernicus", verbose=False)


@pytest.mark.network
def test_real_points() -> None:
    """Mont Blanc and the sea, from both sources."""
    assert 4700 < elv.get_elev_points((6.8652, 45.8326), verbose=False)[0] < 4850
    copernicus = elv.get_elev_points([(6.8652, 45.8326), (-30.0, 45.0)], source="copernicus-90", verbose=False)
    assert 4700 < copernicus[0] < 4850
    assert np.isnan(copernicus[1])


def test_points_in_a_geodataframe_order(fake_copernicus: Callable[..., Path]) -> None:
    """Geometries give one value per position, in order."""
    fake_copernicus(6, 45)
    collection = {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": (6.25, 45.5)}},
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": (6.25, 45.0 + 1 / 12)}},
        ],
    }
    values = elv.get_elev_points(collection, source="copernicus", verbose=False)
    np.testing.assert_allclose(values, [45060 + 6 / 12, 45060 + 11 / 12], atol=1e-4)
