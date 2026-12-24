# Copyright (c) 2025 Titouan Le Gourrierec
"""Elevation of points, read from the tiles that contain them only."""

import math
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import rasterio
from rasterio.errors import WindowError
from rasterio.transform import Affine
from rasterio.windows import Window

from . import _copernicus, settings
from ._cache import resolve_cache_folder, tile_path
from ._core import AWS, _resolve_zoom, terrain_tiles, validate_source
from ._geometry import parse_points
from ._logging import report
from ._tiles import MAX_MERCATOR_LATITUDE, lonlat_to_tile, to_mercator
from ._validation import MAX_ZOOM, validate_bool


METHODS = ("bilinear", "nearest")


def sample_grid(data: np.ndarray, transform: Affine, x: np.ndarray, y: np.ndarray, method: str) -> np.ndarray:
    """
    Interpolate a grid at points.

    Points outside the grid take the value of the nearest edge. With bilinear interpolation, missing neighbors (NaN)
    are ignored, and the weights of the others are scaled so that they sum to one.

    Args:
        data (np.ndarray): The grid, as floats with NaN for missing values.
        transform (Affine): Its transform (without rotation).
        x (np.ndarray): x coordinates of the points, in the CRS of the grid.
        y (np.ndarray): y coordinates of the points.
        method (str): ``"bilinear"`` or ``"nearest"``.

    Returns:
        np.ndarray: The values, NaN where no neighbor has a value.

    """
    height, width = data.shape
    # Position of the points in pixels, from the center of the top-left pixel.
    col = np.clip((np.asarray(x) - transform.c) / transform.a - 0.5, 0, width - 1)
    row = np.clip((np.asarray(y) - transform.f) / transform.e - 0.5, 0, height - 1)
    if method == "nearest":
        return data[np.rint(row).astype(int), np.rint(col).astype(int)].astype(np.float64)

    col0 = np.minimum(np.floor(col).astype(int), max(width - 2, 0))
    row0 = np.minimum(np.floor(row).astype(int), max(height - 2, 0))
    col1, row1 = np.minimum(col0 + 1, width - 1), np.minimum(row0 + 1, height - 1)
    dx, dy = col - col0, row - row0
    total = np.zeros(len(col))
    weights = np.zeros(len(col))
    for r, c, w in (
        (row0, col0, (1 - dx) * (1 - dy)),
        (row0, col1, dx * (1 - dy)),
        (row1, col0, (1 - dx) * dy),
        (row1, col1, dx * dy),
    ):
        values = data[r, c].astype(np.float64)
        valid = ~np.isnan(values) & (w > 0)
        total[valid] += values[valid] * w[valid]
        weights[valid] += w[valid]
    with np.errstate(invalid="ignore", divide="ignore"):
        result = total / weights
    # A point exactly on a pixel center with a missing value has no weight anywhere: it is missing too.
    result[weights == 0] = np.nan
    return result


def _read_float(dataset: rasterio.DatasetReader, window: Window | None = None) -> np.ndarray:
    """Read the first band as float64, with NaN for nodata."""
    data = dataset.read(1, window=window).astype(np.float64)
    if dataset.nodata is not None and not np.isnan(dataset.nodata):
        data[data == dataset.nodata] = np.nan
    return data


def _aws_elevations(
    lonlat: np.ndarray, zoom: int, folder: Path, method: str, *, use_cache: bool, delete_cache: bool, verbose: bool
) -> np.ndarray:
    """Sample the AWS terrain tiles at points."""
    groups: dict[tuple[int, int], list[int]] = defaultdict(list)
    for index, (lon, lat) in enumerate(lonlat):
        groups[lonlat_to_tile(lon, lat, zoom)].append(index)
    x, y = to_mercator(lonlat[:, 0], lonlat[:, 1])

    result = np.full(len(lonlat), np.nan)
    with terrain_tiles(zoom, groups, folder, use_cache=use_cache, delete_cache=delete_cache, verbose=verbose):
        for (tile_x, tile_y), indices in groups.items():
            with rasterio.open(tile_path(folder, zoom, tile_x, tile_y)) as dataset:
                data, transform = _read_float(dataset), dataset.transform
            result[indices] = sample_grid(data, transform, x[indices], y[indices], method)
    return result


def _copernicus_tile_elevations(url: str, lonlat: np.ndarray, method: str) -> np.ndarray:
    """Sample one remote Copernicus tile at points, reading only the window around them."""
    with _copernicus.remote_reading(), rasterio.open(url) as dataset:
        inverse = ~dataset.transform
        cols, rows = inverse * (lonlat[:, 0], lonlat[:, 1])
        full = Window.from_slices((0, dataset.height), (0, dataset.width))
        window = Window.from_slices(
            (math.floor(np.min(rows)) - 1, math.ceil(np.max(rows)) + 2),
            (math.floor(np.min(cols)) - 1, math.ceil(np.max(cols)) + 2),
            boundless=True,
        )
        try:
            window = window.intersection(full)
        except WindowError:  # pragma: no cover - the points are inside the tile
            return np.full(len(lonlat), np.nan)
        data, transform = _read_float(dataset, window), dataset.window_transform(window)
    return sample_grid(data, transform, lonlat[:, 0], lonlat[:, 1], method)


def _copernicus_elevations(lonlat: np.ndarray, source: str, method: str, *, verbose: bool) -> np.ndarray:
    """Sample the Copernicus DEM at points. Points over the sea, where there is no tile, are NaN."""
    groups: dict[str, list[int]] = defaultdict(list)
    for index, (lon, lat) in enumerate(lonlat):
        tile_lon, tile_lat = min(math.floor(lon), 179), min(math.floor(lat), 89)
        groups[_copernicus.tile_url(source, tile_lon, tile_lat)].append(index)
    report(f"Looking for {len(groups)} {_copernicus.NAMES[source]} tiles.", verbose=verbose)
    found = _copernicus.existing_tiles(list(groups))

    result = np.full(len(lonlat), np.nan)
    tasks = [(url, indices) for url, indices in groups.items() if url in found]
    workers = max(1, min(settings.max_workers, len(tasks)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        values = pool.map(lambda task: _copernicus_tile_elevations(task[0], lonlat[task[1]], method), tasks)
        for (_, indices), tile_values in zip(tasks, values, strict=True):
            result[indices] = tile_values
    return result


def get_elev_points(
    points: object,
    zoom: int | None = None,
    *,
    resolution: float | None = None,
    source: str = "aws",
    method: str = "bilinear",
    cache_folder: str | Path | None = None,
    use_cache: bool = True,
    delete_cache: bool = True,
    verbose: bool = True,
) -> np.ndarray:
    """
    Get the elevation of points.

    Only the tiles containing the points are read, so points far apart are cheap.

    Args:
        points (object): Points in WGS84 (EPSG:4326): a ``(lon, lat)`` pair, a sequence of pairs, an array of shape
            ``(n, 2)``, or a geometry (GeoJSON dictionary, shapely geometry, GeoDataFrame...) whose positions are
            used in order.
        zoom (int | None, optional): Zoom level of the AWS Terrain Tiles, between 0 and 14. By default, if
            ``resolution`` is not given either, 14: the finest.
        resolution (float | None, optional): The wanted size of a pixel on the ground, in meters, instead of a
            zoom level (see :func:`get_elev_raster`).
        source (str, optional): ``"aws"``, ``"copernicus"`` or ``"copernicus-90"``, by default "aws".
        method (str, optional): ``"bilinear"`` to interpolate between the 4 nearest pixels, or ``"nearest"`` to
            take the value of the pixel containing the point. By default "bilinear".
        cache_folder (str | Path | None, optional): Folder for the downloaded AWS tiles, by default
            ``settings.cache_folder``.
        use_cache (bool, optional): Reuse the tiles already in the cache folder, by default True.
        delete_cache (bool, optional): Delete the tiles downloaded by this call at the end, by default True.
        verbose (bool, optional): Show a progress bar and progress messages, by default True.

    Returns:
        np.ndarray: The elevation of each point, in meters, as floats. NaN where there is no data (over the sea for
            the Copernicus DEM).

    Raises:
        TypeError: If an argument has the wrong type.
        ValueError: If an argument has an invalid value.
        DownloadError: If a tile cannot be downloaded.

    Examples:
        >>> import elevatr as elv
        >>> elv.get_elev_points((6.8652, 45.8326))  # Mont Blanc
        array([4780.35981147])
        >>> elv.get_elev_points([(2.2945, 48.8584), (-0.1276, 51.5072)], source="copernicus")
        array([36.84058844, 17.0429697 ])

        With a GeoDataFrame of points:

        >>> gdf["elevation"] = elv.get_elev_points(gdf)

    """
    lonlat = parse_points(points)
    validate_bool(verbose, "verbose")
    validate_bool(use_cache, "use_cache")
    validate_bool(delete_cache, "delete_cache")
    source = validate_source(source)
    if method not in METHODS:
        msg = f"method must be one of {METHODS}, got {method!r}."
        raise ValueError(msg)
    if source == AWS and zoom is None and resolution is None:
        zoom = MAX_ZOOM
    lat = np.clip(lonlat[:, 1], -MAX_MERCATOR_LATITUDE, MAX_MERCATOR_LATITUDE)
    bbox = (float(lonlat[:, 0].min()), float(lat.min()), float(lonlat[:, 0].max()), float(lat.max()))
    level = _resolve_zoom(zoom, resolution, bbox, source=source, verbose=verbose)
    folder = resolve_cache_folder(cache_folder)

    if level is None:
        return _copernicus_elevations(lonlat, source, method, verbose=verbose)
    return _aws_elevations(
        lonlat, level, folder, method, use_cache=use_cache, delete_cache=delete_cache, verbose=verbose
    )
