# Copyright (c) 2025 Titouan Le Gourrierec
"""Tests of the validation of user inputs."""

import numpy as np
import pytest
from rasterio.warp import Resampling

from elevatr._validation import (
    validate_bbox,
    validate_bool,
    validate_crs,
    validate_resampling,
    validate_zoom,
)


@pytest.mark.parametrize(
    "locations",
    [
        (-5.14, 41.33, 9.56, 51.09),
        [-5.14, 41.33, 9.56, 51.09],
        (-5, 41, 9, 51),
        tuple(np.array([-5.14, 41.33, 9.56, 51.09])),
        (-180, -90, 180, 90),
    ],
)
def test_validate_bbox_accepts_sequences_of_numbers(locations: tuple[float, ...]) -> None:
    """Tuples, lists, ints and NumPy numbers are accepted, and converted to floats."""
    result = validate_bbox(locations)
    assert result == tuple(float(value) for value in locations)
    assert all(type(value) is float for value in result)


@pytest.mark.parametrize("locations", ["invalid", "1234", None, 42, {1, 2, 3, 4}, (1, 2, "3", 4), (True, 0, 1, 1)])
def test_validate_bbox_rejects_wrong_types(locations: object) -> None:
    """Anything but a sequence of 4 numbers raises a TypeError."""
    with pytest.raises(TypeError):
        validate_bbox(locations)  # ty: ignore[invalid-argument-type]


@pytest.mark.parametrize(
    ("locations", "match"),
    [
        ((1, 2, 3), "must contain 4 numbers"),
        ((0, 0, 1, float("nan")), "finite"),
        ((-181, 0, 1, 1), "Longitudes"),
        ((0, -91, 1, 1), "Latitudes"),
        ((1, 0, 1, 1), "min_lon and max_lon must be different"),
        ((0, 1, 1, 0), "min_lat"),
    ],
)
def test_validate_bbox_rejects_invalid_values(locations: tuple[float, ...], match: str) -> None:
    """Out of range, inverted or degenerate boxes raise a ValueError with a clear message."""
    with pytest.raises(ValueError, match=match):
        validate_bbox(locations)


def test_validate_bbox_accepts_antimeridian_boxes() -> None:
    """min_lon > max_lon is a box crossing the antimeridian."""
    assert validate_bbox((170, 0, -170, 1)) == (170.0, 0.0, -170.0, 1.0)


@pytest.mark.parametrize("zoom", [0, 7, 14, np.int64(5)])
def test_validate_zoom_accepts_integers(zoom: int) -> None:
    """Python and NumPy integers between 0 and 14 are accepted."""
    assert validate_zoom(zoom) == int(zoom)
    assert type(validate_zoom(zoom)) is int


@pytest.mark.parametrize(("zoom", "error"), [(5.0, TypeError), (True, TypeError), ("5", TypeError), (-1, ValueError)])
def test_validate_zoom_rejects_invalid_values(zoom: object, error: type[Exception]) -> None:
    """Non-integers raise a TypeError, out-of-range integers a ValueError."""
    with pytest.raises(error, match="zoom must be an integer between 0 and 14"):
        validate_zoom(zoom)  # ty: ignore[invalid-argument-type]


def test_validate_zoom_rejects_too_high_zoom() -> None:
    """The error message gives the received value."""
    with pytest.raises(ValueError, match="got 20"):
        validate_zoom(20)


@pytest.mark.parametrize("crs", ["EPSG:4326", 2154, "+proj=longlat +datum=WGS84 +no_defs"])
def test_validate_crs_accepts_crs_definitions(crs: object) -> None:
    """EPSG strings and codes, and PROJ strings are accepted."""
    assert validate_crs(crs).to_wkt()


@pytest.mark.parametrize("crs", ["invalid_crs", "EPSG:999999", 3.5])
def test_validate_crs_rejects_invalid_crs(crs: object) -> None:
    """Invalid CRS raise a ValueError."""
    with pytest.raises(ValueError, match="Invalid CRS"):
        validate_crs(crs)


def test_validate_resampling() -> None:
    """Resampling methods are looked up by name."""
    assert validate_resampling("nearest") is Resampling.nearest
    with pytest.raises(ValueError, match="Invalid resampling method"):
        validate_resampling("nope")


def test_validate_bool() -> None:
    """Only real booleans are accepted."""
    assert validate_bool(value=True, name="flag") is True
    with pytest.raises(TypeError, match="flag must be a boolean"):
        validate_bool(1, "flag")
