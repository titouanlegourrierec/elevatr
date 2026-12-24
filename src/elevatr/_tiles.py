# Copyright (c) 2025 Titouan Le Gourrierec
"""Tile calculations and coordinate transformations for the Web Mercator tile grid."""

import math

from pyproj import Transformer

from ._validation import BBox


# Web Mercator is only defined up to this latitude: the tile grid stops there.
MAX_MERCATOR_LATITUDE = 85.05112877980659
# Average size of a terrain tile, in MB.
TILE_SIZE_MB = 0.15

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


def tiles_for_bbox(bbox: BBox, zoom: int) -> list[tuple[int, int]]:
    """
    List the tiles that cover a bounding box.

    Args:
        bbox (BBox): ``(min_lon, min_lat, max_lon, max_lat)`` in WGS84, already validated.
        zoom (int): Zoom level.

    Returns:
        list[tuple[int, int]]: The ``(x, y)`` indices of the tiles, row by row.

    Examples:
        >>> tiles_for_bbox((-5.14, 41.33, 9.56, 51.09), 4)
        [(7, 5), (8, 5)]

    """
    min_lon, min_lat, max_lon, max_lat = bbox
    x_min, y_min = lonlat_to_tile(min_lon, max_lat, zoom)  # top-left corner
    x_max, y_max = lonlat_to_tile(max_lon, min_lat, zoom)  # bottom-right corner
    return [(x, y) for y in range(y_min, y_max + 1) for x in range(x_min, x_max + 1)]


def bbox_to_mercator(bbox: BBox) -> BBox:
    """
    Convert a WGS84 bounding box to Web Mercator (EPSG:3857).

    Latitudes are clamped to the Web Mercator limits.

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
    return float(min_x), float(min_y), float(max_x), float(max_y)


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
