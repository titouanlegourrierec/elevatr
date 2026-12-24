# Copyright (c) 2025 Titouan Le Gourrierec
"""Tile calculations and coordinate transformations for the Web Mercator tile grid."""

import math

import numpy as np
from pyproj import Transformer

from ._validation import BBox


# Web Mercator is only defined up to this latitude: the tile grid stops there.
MAX_MERCATOR_LATITUDE = 85.05112877980659
# Average size of a terrain tile, in MB.
TILE_SIZE_MB = 0.15
# Width of the world in Web Mercator, in meters.
WORLD_WIDTH = 2 * 20037508.342789244
# Width of a terrain tile, in pixels.
TILE_PIXELS = 512

_WGS84_TO_MERCATOR = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)


def _clamp_latitude(lat: float) -> float:
    return max(-MAX_MERCATOR_LATITUDE, min(MAX_MERCATOR_LATITUDE, lat))


def lonlat_to_tile(lon: float, lat: float, zoom: int) -> tuple[int, int]:
    """
    Convert geographic coordinates to the indices of the tile that contains them.

    The tile grid is the Slippy Map one: https://wiki.openstreetmap.org/wiki/Slippy_map_tilenames.
    Latitudes are clamped to the Web Mercator limits and indices to ``[0, 2**zoom - 1]``.

    Args:
        lon (float): Longitude in degrees, between -180 and 180.
        lat (float): Latitude in degrees, between -90 and 90.
        zoom (int): Zoom level.

    Returns:
        tuple[int, int]: The tile indices ``(x, y)``.

    Examples:
        >>> lonlat_to_tile(0, 0, 2)
        (2, 2)
        >>> lonlat_to_tile(180, 85, 4)
        (15, 0)

    """
    lat_rad = math.radians(_clamp_latitude(lat))
    x = (lon + 180.0) / 360.0
    y = (1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0

    n_tiles = 2**zoom
    x_tile = min(n_tiles - 1, max(0, int(x * n_tiles)))
    y_tile = min(n_tiles - 1, max(0, int(y * n_tiles)))
    return x_tile, y_tile


def crosses_antimeridian(bbox: BBox) -> bool:
    """Return True if a bounding box crosses the antimeridian, that is if ``min_lon > max_lon``."""
    return bbox[0] > bbox[2]


def tile_placements(bbox: BBox, zoom: int) -> list[tuple[int, int, float]]:
    """
    List the tiles that cover a bounding box, with the horizontal shift to apply to each one.

    A box crossing the antimeridian is covered by the tiles east of ``min_lon`` and the tiles west of ``max_lon``;
    the latter are shifted by the width of the world, so that the raster is continuous. At low zoom levels, the same
    tile can appear twice, with and without shift.

    Args:
        bbox (BBox): ``(min_lon, min_lat, max_lon, max_lat)`` in WGS84, already validated.
        zoom (int): Zoom level.

    Returns:
        list[tuple[int, int, float]]: ``(x, y, x_shift)`` of each tile, with ``x_shift`` in Web Mercator meters.

    Examples:
        >>> tile_placements((179.5, 1, -179.5, 2), 3)
        [(7, 3, 0.0), (0, 3, 40075016.68557849)]

    """
    min_lon, min_lat, max_lon, max_lat = bbox
    x_min, y_min = lonlat_to_tile(min_lon, max_lat, zoom)  # top-left corner
    x_max, y_max = lonlat_to_tile(max_lon, min_lat, zoom)  # bottom-right corner
    if crosses_antimeridian(bbox):
        columns = [(x, 0.0) for x in range(x_min, 2**zoom)] + [(x, WORLD_WIDTH) for x in range(x_max + 1)]
    else:
        columns = [(x, 0.0) for x in range(x_min, x_max + 1)]
    return [(x, y, shift) for y in range(y_min, y_max + 1) for x, shift in columns]


def tiles_for_bbox(bbox: BBox, zoom: int) -> list[tuple[int, int]]:
    """
    List the distinct tiles that cover a bounding box.

    Args:
        bbox (BBox): ``(min_lon, min_lat, max_lon, max_lat)`` in WGS84, already validated.
        zoom (int): Zoom level.

    Returns:
        list[tuple[int, int]]: The ``(x, y)`` indices of the tiles, row by row.

    Examples:
        >>> tiles_for_bbox((-5.14, 41.33, 9.56, 51.09), 4)
        [(7, 5), (8, 5)]

    """
    return list(dict.fromkeys((x, y) for x, y, _ in tile_placements(bbox, zoom)))


def bbox_to_mercator(bbox: BBox) -> BBox:
    """
    Convert a WGS84 bounding box to Web Mercator (EPSG:3857).

    Latitudes are clamped to the Web Mercator limits. For a box crossing the antimeridian, ``max_x`` is beyond the
    edge of the world (``max_x > 20037508``), so that ``min_x < max_x``.

    Args:
        bbox (BBox): ``(min_lon, min_lat, max_lon, max_lat)`` in WGS84.

    Returns:
        BBox: ``(min_x, min_y, max_x, max_y)`` in meters.

    Examples:
        >>> [round(v) for v in bbox_to_mercator((-5.14, 41.33, 9.56, 51.09))]
        [-572182, 5061139, 1064214, 6637229]

    """
    min_lon, min_lat, max_lon, max_lat = bbox
    min_x, min_y = _WGS84_TO_MERCATOR.transform(min_lon, _clamp_latitude(min_lat))
    max_x, max_y = _WGS84_TO_MERCATOR.transform(max_lon, _clamp_latitude(max_lat))
    if crosses_antimeridian(bbox):
        max_x += WORLD_WIDTH
    return float(min_x), float(min_y), float(max_x), float(max_y)


def to_mercator(lon: np.ndarray, lat: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """
    Convert WGS84 coordinates to Web Mercator, with latitudes clamped to the Web Mercator limits.

    Args:
        lon (np.ndarray): Longitudes, in degrees.
        lat (np.ndarray): Latitudes, in degrees.

    Returns:
        tuple[np.ndarray, np.ndarray]: The x and y coordinates, in meters.

    """
    lat = np.clip(lat, -MAX_MERCATOR_LATITUDE, MAX_MERCATOR_LATITUDE)
    x, y = _WGS84_TO_MERCATOR.transform(np.asarray(lon, dtype=np.float64), lat)
    return np.asarray(x), np.asarray(y)


def ground_resolution(zoom: int, latitude: float) -> float:
    """
    Return the size of a pixel of the terrain tiles on the ground.

    Args:
        zoom (int): Zoom level.
        latitude (float): Latitude, in degrees: Web Mercator pixels shrink on the ground away from the equator.

    Returns:
        float: The size of a pixel, in meters.

    Examples:
        >>> round(ground_resolution(10, 0), 1)
        76.4

    """
    return WORLD_WIDTH / (TILE_PIXELS * 2**zoom) * math.cos(math.radians(_clamp_latitude(latitude)))


def zoom_for_resolution(resolution: float, bbox: BBox, max_zoom: int = 14) -> int:
    """
    Return the lowest zoom level whose pixels are at most ``resolution`` meters wide everywhere in a bounding box.

    Args:
        resolution (float): The wanted size of a pixel on the ground, in meters.
        bbox (BBox): ``(min_lon, min_lat, max_lon, max_lat)`` in WGS84.
        max_zoom (int, optional): The highest zoom level available, by default 14.

    Returns:
        int: The zoom level, at most ``max_zoom`` even if its pixels are larger than ``resolution``.

    Examples:
        >>> zoom_for_resolution(30, (6.8, 45.8, 6.9, 45.9))
        11

    """
    _, min_lat, _, max_lat = bbox
    # Pixels are the largest on the ground at the latitude closest to the equator.
    latitude = 0.0 if min_lat <= 0 <= max_lat else min(abs(min_lat), abs(max_lat))
    for zoom in range(max_zoom + 1):
        if ground_resolution(zoom, latitude) <= resolution:
            return zoom
    return max_zoom


def estimate_size_gb(bbox: BBox, zoom: int) -> float:
    """
    Estimate the size of the tiles to download.

    Args:
        bbox (BBox): ``(min_lon, min_lat, max_lon, max_lat)`` in WGS84.
        zoom (int): Zoom level.

    Returns:
        float: The estimated size, in GB.

    """
    return len(tiles_for_bbox(bbox, zoom)) * TILE_SIZE_MB / 1024
