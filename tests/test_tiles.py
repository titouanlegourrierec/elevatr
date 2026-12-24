# Copyright (c) 2025 Titouan Le Gourrierec
"""Tests of the tile grid calculations."""

import doctest

import pytest

from elevatr import _tiles
from elevatr._tiles import bbox_to_mercator, estimate_size_gb, lonlat_to_tile, tiles_for_bbox


@pytest.mark.parametrize(
    ("lon", "lat", "zoom", "expected"),
    [
        (0, 0, 2, (2, 2)),  # Center of the map
        (-180, 0, 2, (0, 2)),  # Left edge
        (180, 0, 2, (3, 2)),  # Right edge
        (0, 85, 2, (2, 0)),  # Near the North Pole
        (0, -85, 2, (2, 3)),  # Near the South Pole
        (0, 90, 3, (4, 0)),  # Beyond the Web Mercator limit: clamped
        (0, -90, 3, (4, 7)),
        (-180, -85, 0, (0, 0)),  # Minimum zoom level
        (180, 85, 0, (0, 0)),
        (0, 0, 20, (524288, 524288)),  # High zoom level
    ],
)
def test_lonlat_to_tile(lon: float, lat: float, zoom: int, expected: tuple[int, int]) -> None:
    """Coordinates are converted to the indices of the tile that contains them."""
    assert lonlat_to_tile(lon, lat, zoom) == expected


def test_tiles_for_bbox_single_tile_at_zoom_0() -> None:
    """At zoom 0 the whole world is one tile."""
    assert tiles_for_bbox((-170, -80, 170, 80), 0) == [(0, 0)]


def test_tiles_for_bbox_covers_the_box_row_by_row() -> None:
    """The tiles form a rectangle, listed row by row from the north-west corner."""
    tiles = tiles_for_bbox((-5.14, 41.33, 9.56, 51.09), 6)
    assert tiles == [(x, y) for y in (21, 22, 23) for x in (31, 32, 33)]


def test_tiles_for_bbox_whole_world() -> None:
    """The whole world at zoom 2 is 16 tiles, none out of range."""
    tiles = tiles_for_bbox((-180, -90, 180, 90), 2)
    assert len(tiles) == 16
    assert all(0 <= x < 4 and 0 <= y < 4 for x, y in tiles)


def test_bbox_to_mercator() -> None:
    """WGS84 bounds are converted to Web Mercator meters, with polar latitudes clamped."""
    min_x, min_y, max_x, max_y = bbox_to_mercator((-180, -90, 180, 90))
    assert min_x == pytest.approx(-20037508.34)
    assert max_y == pytest.approx(20037508.34)
    assert min_y == pytest.approx(-max_y)
    assert max_x == pytest.approx(-min_x)


def test_estimate_size_gb() -> None:
    """The estimate is proportional to the number of tiles."""
    assert estimate_size_gb((-170, -80, 170, 80), 0) == pytest.approx(0.15 / 1024)
    assert estimate_size_gb((-180, -90, 180, 90), 2) == pytest.approx(16 * 0.15 / 1024)


def test_docstring_examples() -> None:
    """The examples in the docstrings are correct."""
    result = doctest.testmod(_tiles)
    assert result.attempted > 0
    assert result.failed == 0
