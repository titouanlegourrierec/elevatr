# Copyright (c) 2025 Titouan Le Gourrierec
"""Tests of contour lines."""

import json
from pathlib import Path

import numpy as np
import pytest
from rasterio.transform import Affine, from_origin

from elevatr import Raster
from elevatr._contours import contour_levels, contour_lines


# 20 x 20 pixels of 100 m, rising by 10 m per column towards the east: values 0 to 190.
RAMP = np.tile(np.arange(20, dtype=np.float32) * 10, (20, 1))
TRANSFORM = from_origin(700_000, 5_650_000, 100, 100)
META = {"crs": "EPSG:3857", "transform": TRANSFORM, "nodata": -9999}


def test_levels_from_an_interval() -> None:
    """Multiples of the interval within the range of the data."""
    assert contour_levels(RAMP, 50, None) == [0, 50, 100, 150]
    assert contour_levels(RAMP + 1, 50, None) == [50, 100, 150]


def test_levels_given() -> None:
    """Given levels are sorted."""
    assert contour_levels(RAMP, None, [120, 35]) == [35, 120]


def test_automatic_levels() -> None:
    """About 10 round levels by default, empty without data."""
    levels = contour_levels(RAMP, None, None)
    assert 5 <= len(levels) <= 11
    assert all(level % 10 == 0 for level in levels)
    assert contour_levels(np.full((2, 2), np.nan), None, None) == []


@pytest.mark.parametrize(
    ("interval", "levels", "error", "match"),
    [
        (50, [100], ValueError, "either interval or levels"),
        (-5, None, ValueError, "positive"),
        ("50", None, TypeError, "interval must be a number"),
        (None, ["a"], TypeError, "levels must be"),
        (None, "100", TypeError, "levels must be"),
    ],
)
def test_invalid_levels(interval: object, levels: object, error: type[Exception], match: str) -> None:
    """Interval and levels are checked."""
    with pytest.raises(error, match=match):
        contour_levels(RAMP, interval, levels)  # ty: ignore[invalid-argument-type]


def test_lines_are_placed_in_the_crs() -> None:
    """On an eastward ramp, the 100 m line is vertical, halfway between the centers of columns 9 and 11."""
    lines = contour_lines(RAMP, TRANSFORM, [100, 1000])
    assert list(lines) == [100]  # no line at 1000 m
    (line,) = lines[100]
    np.testing.assert_allclose(line[:, 0], 700_000 + 10.5 * 100)
    assert line[:, 1].min() == pytest.approx(5_650_000 - 19.5 * 100)
    assert line[:, 1].max() == pytest.approx(5_650_000 - 0.5 * 100)


def test_lines_with_flipped_axes() -> None:
    """Rasters with rows going north or columns going west give the same lines."""
    transform = Affine(-100, 0, 702_000, 0, 100, 5_648_000)  # mirrored in both directions
    lines = contour_lines(RAMP[::-1, ::-1], transform, [100])
    np.testing.assert_allclose(lines[100][0][:, 0], 702_000 - 9.5 * 100)


def test_lines_stop_at_missing_pixels() -> None:
    """A row of missing pixels cuts the lines in two."""
    data = RAMP.copy()
    data[10] = np.nan
    assert len(contour_lines(data, TRANSFORM, [100])[100]) == 2


def test_rotated_rasters_are_rejected() -> None:
    """Contour lines need a grid aligned with the axes."""
    with pytest.raises(ValueError, match="rotation"):
        contour_lines(RAMP, Affine(100, 10, 0, 0, -100, 0), [100])


def test_raster_contours_as_geojson(tmp_path: Path) -> None:
    """Raster.contours returns a FeatureCollection in WGS84 by default, and can write it."""
    raster = Raster(RAMP, META)
    path = tmp_path / "contours.geojson"
    collection = raster.contours(50, file_path=path)
    assert collection["type"] == "FeatureCollection"
    # The 0 m line follows the lowest column: with a sea at 0 m, it is the coastline.
    assert [feature["properties"]["elevation"] for feature in collection["features"]] == [0, 50, 100, 150]
    lon, lat = collection["features"][0]["geometry"]["coordinates"][0][0]
    assert 6 < lon < 7 and 45 < lat < 46  # noqa: PT018
    assert json.loads(path.read_text()) == collection

    native = raster.contours(levels=[100], crs=None)
    assert native["features"][0]["geometry"]["coordinates"][0][0][0] == pytest.approx(701_050)


def test_contours_skip_nodata() -> None:
    """Nodata pixels are not taken as real values."""
    data = RAMP.copy()
    data[:, :5] = -9999
    levels = [feature["properties"]["elevation"] for feature in Raster(data, META).contours(50)["features"]]
    assert levels == [50, 100, 150]


def test_contours_need_a_transform() -> None:
    """A raster without transform has no coordinates."""
    with pytest.raises(ValueError, match="no transform"):
        Raster(RAMP, {}).contours(50)
