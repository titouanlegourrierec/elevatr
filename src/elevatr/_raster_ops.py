# Copyright (c) 2025 Titouan Le Gourrierec
"""Raster operations: merging tiles and reprojecting."""

import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio import CRS
from rasterio.merge import merge
from rasterio.transform import array_bounds, from_origin
from rasterio.warp import Resampling, calculate_default_transform, reproject, transform_bounds

from ._download import IMAGERY_SOURCES_TAG
from ._validation import BBox


NODATA = -9999


def default_nodata(dtype: np.dtype) -> float | int:
    """
    Choose a nodata value for a data type.

    Args:
        dtype (np.dtype): The data type of the raster.

    Returns:
        float | int: NaN for floating types, otherwise ``NODATA`` if it fits in the type, else the type's minimum.

    """
    dtype = np.dtype(dtype)
    if np.issubdtype(dtype, np.floating):
        return math.nan
    info = np.iinfo(dtype.name)
    return NODATA if info.min <= NODATA <= info.max else int(info.min)


def _snap_bounds(bounds: BBox, origin: tuple[float, float], resolution: tuple[float, float]) -> BBox:
    """
    Expand bounds outwards to the pixel grid of the tiles, so that pixels are copied without resampling.

    Args:
        bounds (BBox): ``(min_x, min_y, max_x, max_y)``.
        origin (tuple[float, float]): A corner of a pixel of the grid.
        resolution (tuple[float, float]): Pixel size ``(x, y)``, both positive.

    Returns:
        BBox: The snapped bounds.

    """
    x0, y0 = origin
    res_x, res_y = resolution
    eps = 1e-6  # tolerance, in pixels, for bounds already on the grid
    min_x = x0 + math.floor((bounds[0] - x0) / res_x + eps) * res_x
    max_x = x0 + math.ceil((bounds[2] - x0) / res_x - eps) * res_x
    min_y = y0 + math.floor((bounds[1] - y0) / res_y + eps) * res_y
    max_y = y0 + math.ceil((bounds[3] - y0) / res_y - eps) * res_y
    return min_x, min_y, max_x, max_y


def merge_tiles(paths: Sequence[Path], bounds: BBox | None = None) -> tuple[np.ndarray, dict[str, Any], str]:
    """
    Merge tiles into a single raster.

    Tiles are opened one after the other, so the number of open files stays small whatever the number of tiles.

    Args:
        paths (Sequence[Path]): Paths of the tiles, all in the same CRS and at the same resolution.
        bounds (BBox | None, optional): If given, only this area is kept, expanded to whole pixels.
            ``(min_x, min_y, max_x, max_y)`` in the CRS of the tiles.

    Returns:
        tuple[np.ndarray, dict[str, Any], str]: The merged data with shape ``(1, height, width)``, its rasterio
            profile, and the imagery sources of the tiles.

    Raises:
        ValueError: If ``paths`` is empty.

    """
    if not paths:
        msg = "No tiles to merge."
        raise ValueError(msg)

    with rasterio.open(paths[0]) as first:
        crs, dtype, transform = first.crs, first.dtypes[0], first.transform

    imagery_sources: set[str] = set()
    for path in paths:
        with rasterio.open(path) as dataset:
            sources = dataset.tags().get(IMAGERY_SOURCES_TAG, "")
            imagery_sources.update(source.strip() for source in sources.split(",") if source.strip())

    if bounds is not None:
        bounds = _snap_bounds(bounds, (transform.c, transform.f), (abs(transform.a), abs(transform.e)))

    nodata = default_nodata(np.dtype(dtype))
    mosaic, out_transform = merge([str(path) for path in paths], bounds=bounds, nodata=nodata)

    profile = {
        "driver": "GTiff",
        "dtype": mosaic.dtype.name,
        "count": 1,
        "height": mosaic.shape[1],
        "width": mosaic.shape[2],
        "crs": crs,
        "transform": out_transform,
        "nodata": nodata,
    }
    return mosaic, profile, ", ".join(sorted(imagery_sources))


def reproject_data(
    data: np.ndarray,
    profile: dict[str, Any],
    dst_crs: CRS,
    resampling: Resampling = Resampling.bilinear,
) -> tuple[np.ndarray, dict[str, Any]]:
    """
    Reproject a single-band raster.

    Args:
        data (np.ndarray): The data, with shape ``(height, width)``.
        profile (dict[str, Any]): Its rasterio profile, with at least ``crs`` and ``transform``.
        dst_crs (CRS): The target CRS.
        resampling (Resampling, optional): The resampling method, by default bilinear.

    Returns:
        tuple[np.ndarray, dict[str, Any]]: The reprojected data and its updated profile. Pixels outside the source
            raster are set to the nodata value.

    """
    height, width = data.shape
    src_crs, src_transform = profile["crs"], profile["transform"]
    nodata = profile.get("nodata")
    if nodata is None:
        nodata = default_nodata(data.dtype)

    # GDAL suggests the resolution, but rounds the size of the grid, which can crop up to a pixel on an edge:
    # the grid is rebuilt so that it covers the whole footprint of the source.
    src_bounds = array_bounds(height, width, src_transform)
    suggested, _, _ = calculate_default_transform(src_crs, dst_crs, width, height, *src_bounds)
    res_x, res_y = abs(suggested.a), abs(suggested.e)
    left, bottom, right, top = transform_bounds(src_crs, dst_crs, *src_bounds, densify_pts=21)
    dst_width = max(1, math.ceil((right - left) / res_x - 1e-6))
    dst_height = max(1, math.ceil((top - bottom) / res_y - 1e-6))
    dst_transform = from_origin(left, top, res_x, res_y)
    destination = np.full((dst_height, dst_width), nodata, dtype=data.dtype)
    reproject(
        source=data,
        destination=destination,
        src_transform=src_transform,
        src_crs=src_crs,
        src_nodata=nodata,
        dst_transform=dst_transform,
        dst_crs=dst_crs,
        dst_nodata=nodata,
        resampling=resampling,
    )

    new_profile = {
        **profile,
        "crs": dst_crs,
        "transform": dst_transform,
        "height": dst_height,
        "width": dst_width,
        "nodata": nodata,
    }
    return destination, new_profile
