# Copyright (c) 2025 Titouan Le Gourrierec
"""
Access to the Copernicus DEM (GLO-30 and GLO-90), from the AWS Open Data registry.

The tiles cover 1° x 1° in WGS84 and are Cloud Optimized GeoTIFFs: only the needed part of each tile is read over
HTTP, so nothing is downloaded to the cache. Tiles that would only cover the sea do not exist.
"""

import math
from collections.abc import Generator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import Any

import numpy as np
import rasterio
import requests
from rasterio import CRS
from rasterio.errors import RasterioIOError, WindowError
from rasterio.transform import Affine, from_origin
from rasterio.warp import Resampling, reproject
from rasterio.windows import Window, from_bounds

from . import settings
from ._download import USER_AGENT, make_session
from ._logging import report
from ._raster_ops import snap_bounds
from ._validation import BBox
from .exceptions import DownloadError


SOURCES = ("copernicus", "copernicus-90")
_BUCKETS = {"copernicus": ("copernicus-dem-30m", "10"), "copernicus-90": ("copernicus-dem-90m", "30")}
_PIXELS_PER_DEGREE = {"copernicus": 3600, "copernicus-90": 1200}
# Average size of the data read for one pixel, compressed, in bytes.
_BYTES_PER_PIXEL = 3.5
NAMES = {"copernicus": "Copernicus DEM GLO-30", "copernicus-90": "Copernicus DEM GLO-90"}
ATTRIBUTION = (
    "© DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the "
    "European Union and ESA; all rights reserved"
)
_MISSING_STATUS = {403, 404}


def tile_name(source: str, lon: int, lat: int) -> str:
    """
    Return the name of the tile whose south-west corner is ``(lon, lat)``.

    Examples:
        >>> tile_name("copernicus", 6, 45)
        'Copernicus_DSM_COG_10_N45_00_E006_00_DEM'
        >>> tile_name("copernicus-90", -1, -1)
        'Copernicus_DSM_COG_30_S01_00_W001_00_DEM'

    """
    _, code = _BUCKETS[source]
    north_south = f"N{lat:02d}" if lat >= 0 else f"S{-lat:02d}"
    east_west = f"E{lon:03d}" if lon >= 0 else f"W{-lon:03d}"
    return f"Copernicus_DSM_COG_{code}_{north_south}_00_{east_west}_00_DEM"


def tile_url(source: str, lon: int, lat: int) -> str:
    """Return the URL of the tile whose south-west corner is ``(lon, lat)``."""
    bucket, _ = _BUCKETS[source]
    name = tile_name(source, lon, lat)
    return f"https://{bucket}.s3.amazonaws.com/{name}/{name}.tif"


def tile_placements(bbox: BBox) -> list[tuple[int, int, float]]:
    """
    List the tiles covering a bounding box.

    Args:
        bbox (BBox): ``(min_lon, min_lat, max_lon, max_lat)`` in WGS84. ``min_lon > max_lon`` crosses the
            antimeridian.

    Returns:
        list[tuple[int, int, float]]: ``(lon, lat, x_shift)`` of each tile: its south-west corner, and the shift to
            apply to it in degrees (360 for the tiles beyond the antimeridian).

    Examples:
        >>> tile_placements((6.5, 45.5, 7.5, 45.9))
        [(6, 45, 0.0), (7, 45, 0.0)]
        >>> tile_placements((179.5, 0.2, -179.5, 0.8))
        [(179, 0, 0.0), (-180, 0, 360.0)]

    """
    min_lon, min_lat, max_lon, max_lat = bbox
    # A box ending exactly on a degree does not need the next tile.
    last = lambda value: math.ceil(value) - 1  # noqa: E731
    rows = range(max(-90, math.floor(min_lat)), min(89, last(max_lat)) + 1)
    if min_lon > max_lon:
        columns = [(lon, 0.0) for lon in range(math.floor(min_lon), 180)]
        columns += [(lon, 360.0) for lon in range(-180, min(179, last(max_lon)) + 1)]
    else:
        columns = [(lon, 0.0) for lon in range(max(-180, math.floor(min_lon)), min(179, last(max_lon)) + 1)]
    return [(lon, lat, shift) for lat in reversed(rows) for lon, shift in columns]


def _width_divisor(lat: int) -> float:
    """Return how many times fewer columns a tile has at this latitude than at the equator."""
    band = abs(lat + 0.5)
    for limit, divisor in ((50, 1), (60, 1.5), (70, 2), (80, 3), (85, 5)):
        if band < limit:
            return divisor
    return 10


def estimate_size_gb(bbox: BBox, source: str) -> float:
    """
    Estimate the size of the data to read for a bounding box.

    Args:
        bbox (BBox): ``(min_lon, min_lat, max_lon, max_lat)`` in WGS84.
        source (str): ``"copernicus"`` or ``"copernicus-90"``.

    Returns:
        float: The estimated size, in GB.

    """
    min_lon, min_lat, max_lon, max_lat = bbox
    width = (max_lon - min_lon) % 360 or 360
    pixels_per_degree = _PIXELS_PER_DEGREE[source]
    pixels = width * (max_lat - min_lat) * pixels_per_degree**2 / _width_divisor(int((min_lat + max_lat) / 2))
    return pixels * _BYTES_PER_PIXEL / 1024**3


def tile_exists(session: requests.Session, url: str, *, timeout: float) -> bool:
    """
    Check that a tile exists.

    Raises:
        DownloadError: If the server cannot be reached or answers with an error other than "not found".

    """
    try:
        response = session.head(url, timeout=timeout)
    except requests.RequestException as e:
        msg = f"Failed to reach {url}: {e}"
        raise DownloadError(msg) from e
    if response.status_code in _MISSING_STATUS:
        return False
    if not response.ok:
        msg = f"Failed to reach {url}: HTTP {response.status_code}."
        raise DownloadError(msg)
    return True


def existing_tiles(urls: Sequence[str]) -> set[str]:
    """Return the URLs of the tiles that exist, checked in parallel."""
    unique = list(dict.fromkeys(urls))
    workers = max(1, min(settings.max_workers, len(unique)))
    with (
        make_session(pool_size=workers, max_retries=settings.max_retries) as session,
        ThreadPoolExecutor(max_workers=workers) as pool,
    ):
        exists = list(pool.map(lambda url: tile_exists(session, url, timeout=settings.timeout), unique))
    return {url for url, found in zip(unique, exists, strict=True) if found}


def _gdal_options() -> dict[str, Any]:
    """GDAL options to read Cloud Optimized GeoTIFFs over HTTP efficiently."""
    return {
        "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",  # do not list the bucket to look for side files
        "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
        "GDAL_HTTP_TIMEOUT": max(1, math.ceil(settings.timeout)),
        "GDAL_HTTP_MAX_RETRY": settings.max_retries,
        "GDAL_HTTP_RETRY_DELAY": 0.5,
        "GDAL_HTTP_USERAGENT": USER_AGENT,
        "VSI_CACHE": "TRUE",
    }


@contextmanager
def remote_reading() -> Generator[None, None, None]:
    """Configure GDAL for remote reading in the current thread, and turn its errors into DownloadError."""
    try:
        with rasterio.Env(**_gdal_options()):
            yield
    except RasterioIOError as e:
        msg = f"Failed to read the Copernicus DEM: {e}"
        raise DownloadError(msg) from e


def _tile_grid(url: str) -> tuple[CRS, Affine]:
    """Return the CRS and transform of a tile."""
    with remote_reading(), rasterio.open(url) as dataset:
        return dataset.crs, dataset.transform


def _read_window(url: str, shift: float, bounds: BBox) -> tuple[np.ndarray, Affine] | None:
    """Read the part of a tile inside ``bounds`` once moved by ``shift``, with a margin of one pixel."""
    left, bottom, right, top = bounds
    with remote_reading(), rasterio.open(url) as dataset:
        full = Window.from_slices((0, dataset.height), (0, dataset.width))
        wanted = from_bounds(left - shift, bottom, right - shift, top, dataset.transform)
        wanted = wanted.round_offsets(op="floor").round_lengths(op="ceil")
        row, col = int(wanted.row_off), int(wanted.col_off)
        padded = Window.from_slices(
            (row - 1, row + int(wanted.height) + 1), (col - 1, col + int(wanted.width) + 1), boundless=True
        )
        try:
            window = padded.intersection(full)
        except WindowError:
            return None
        data = dataset.read(1, window=window).astype(np.float32)
        t = dataset.window_transform(window)
    return data, Affine(t.a, t.b, t.c + shift, t.d, t.e, t.f)


def mosaic(tiles: Sequence[tuple[str, float]], bounds: BBox | None) -> tuple[np.ndarray, dict[str, Any]]:
    """
    Read tiles in parallel and place them on the grid of the finest one.

    Tiles north of 50° have fewer columns: they are resampled (nearest neighbor) to the finest grid.

    Args:
        tiles (Sequence[tuple[str, float]]): ``(url, x_shift)`` of each tile.
        bounds (BBox | None): The area to keep, rounded outwards to whole pixels, or None for the whole tiles.

    Returns:
        tuple[np.ndarray, dict[str, Any]]: The data with shape ``(1, height, width)``, NaN where there is no tile,
            and its rasterio profile.

    """
    workers = max(1, min(settings.max_workers, len(tiles)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        grids = list(pool.map(_tile_grid, [url for url, _ in tiles]))
        crs = grids[0][0]
        finest = min((transform for _, transform in grids), key=lambda t: abs(t.a))
        res = (abs(finest.a), abs(finest.e))
        if bounds is None:  # the union of the tiles, which cover 1° x 1°
            lefts = [t.c + shift for (_, t), (_, shift) in zip(grids, tiles, strict=True)]
            tops = [t.f for _, t in grids]
            bounds = (min(lefts), min(tops) - 1, max(lefts) + 1, max(tops))
        left, bottom, right, top = snap_bounds(bounds, (finest.c, finest.f), res)
        width, height = round((right - left) / res[0]), round((top - bottom) / res[1])
        transform = from_origin(left, top, *res)
        parts = list(pool.map(lambda tile: _read_window(tile[0], tile[1], (left, bottom, right, top)), tiles))

    data = np.full((height, width), np.nan, dtype=np.float32)
    for part in parts:
        if part is None:
            continue
        values, part_transform = part
        reproject(
            source=values,
            destination=data,
            src_transform=part_transform,
            src_crs=crs,
            dst_transform=transform,
            dst_crs=crs,
            resampling=Resampling.nearest,
            dst_nodata=np.nan,
            init_dest_nodata=False,  # keep the tiles already placed
        )
    profile = {
        "driver": "GTiff",
        "dtype": "float32",
        "count": 1,
        "height": height,
        "width": width,
        "crs": crs,
        "transform": transform,
        "nodata": np.nan,
    }
    return data[np.newaxis], profile


def load(bbox: BBox, source: str, *, clip_to_bbox: bool, verbose: bool) -> tuple[np.ndarray, dict[str, Any], str]:
    """
    Read the Copernicus DEM over a bounding box.

    Args:
        bbox (BBox): ``(min_lon, min_lat, max_lon, max_lat)`` in WGS84.
        source (str): ``"copernicus"`` (GLO-30) or ``"copernicus-90"`` (GLO-90).
        clip_to_bbox (bool): Crop to the bounding box, rounded outwards to whole pixels, instead of keeping whole
            tiles.
        verbose (bool): Show progress messages.

    Returns:
        tuple[np.ndarray, dict[str, Any], str]: The data with shape ``(1, height, width)``, its rasterio profile,
            and the name of the source.

    Raises:
        DownloadError: If no tile covers the area, or if a tile cannot be read.

    """
    placements = tile_placements(bbox)
    urls = [tile_url(source, lon, lat) for lon, lat, _ in placements]
    report(f"Looking for {len(set(urls))} {NAMES[source]} tiles.", verbose=verbose)
    found = existing_tiles(urls)
    kept = [(url, shift) for url, (_, _, shift) in zip(urls, placements, strict=True) if url in found]
    if not kept:
        msg = f"No {NAMES[source]} tile covers this area: there are no tiles over the sea."
        raise DownloadError(msg)

    report(f"Reading {len(kept)} tiles.", verbose=verbose)
    min_lon, min_lat, max_lon, max_lat = bbox
    bounds = (min_lon, min_lat, max_lon + 360 if min_lon > max_lon else max_lon, max_lat) if clip_to_bbox else None
    data, profile = mosaic(kept, bounds)
    return data, profile, NAMES[source]
