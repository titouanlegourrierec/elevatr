# Copyright (c) 2025 Titouan Le Gourrierec
"""Raster operations: merging tiles and reprojecting."""

import math
import warnings
from collections.abc import Sequence
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import numpy as np
import pyproj
import rasterio
from rasterio import CRS
from rasterio.errors import WindowError
from rasterio.io import MemoryFile
from rasterio.merge import merge
from rasterio.transform import Affine, array_bounds, from_origin
from rasterio.warp import Resampling, calculate_default_transform, reproject, transform_bounds
from rasterio.windows import Window, from_bounds

from ._download import IMAGERY_SOURCES_TAG
from ._tiles import WORLD_WIDTH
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


def snap_bounds(bounds: BBox, origin: tuple[float, float], resolution: tuple[float, float]) -> BBox:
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


def _read_shifted(
    dataset: Any,  # noqa: ANN401
    shift: float,
    bounds: BBox | None,
    stack: ExitStack,
) -> Any | None:  # noqa: ANN401
    """Copy in memory the part of a dataset inside ``bounds`` once moved by ``shift``, or None if there is none."""
    window = Window.from_slices((0, dataset.height), (0, dataset.width))
    if bounds is not None:
        wanted = from_bounds(bounds[0] - shift, bounds[1], bounds[2] - shift, bounds[3], dataset.transform)
        try:
            window = wanted.round_offsets(op="floor").round_lengths(op="ceil").intersection(window)
        except WindowError:
            return None
    data = dataset.read(window=window)
    t = dataset.window_transform(window)
    profile = {
        "driver": "GTiff",
        "dtype": data.dtype.name,
        "count": data.shape[0],
        "height": data.shape[1],
        "width": data.shape[2],
        "crs": dataset.crs,
        "transform": Affine(t.a, t.b, t.c + shift, t.d, t.e, t.f),
        "nodata": dataset.nodata,
    }
    memfile = stack.enter_context(MemoryFile())
    with memfile.open(**profile) as copy:
        copy.write(data)
    return stack.enter_context(memfile.open())


def _merge(
    paths: Sequence[Path | str],
    x_shifts: Sequence[float] | None,
    **kwargs: Any,  # noqa: ANN401
) -> tuple[np.ndarray, Affine]:
    """
    Merge tiles, some of them possibly moved horizontally.

    Without shift, rasterio opens the files one after the other. With shifts, it needs them all open: the moved ones
    are read (only inside the bounds) and copied in memory.
    """
    if x_shifts is None or not any(x_shifts):
        return merge([str(path) for path in paths], **kwargs)
    with ExitStack() as stack:
        sources = []
        for path, shift in zip(paths, x_shifts, strict=True):
            dataset = stack.enter_context(rasterio.open(path))
            if shift:
                dataset = _read_shifted(dataset, shift, kwargs.get("bounds"), stack)
            if dataset is not None:
                sources.append(dataset)
        return merge(sources, **kwargs)


def merge_tiles(
    paths: Sequence[Path | str],
    bounds: BBox | None = None,
    x_shifts: Sequence[float] | None = None,
) -> tuple[np.ndarray, dict[str, Any], str]:
    """
    Merge tiles into a single raster.

    Tiles are opened one after the other, so the number of open files stays small whatever the number of tiles.

    Args:
        paths (Sequence[Path | str]): Paths or URLs of the tiles, all in the same CRS. If their resolutions differ,
            the finest one is used.
        bounds (BBox | None, optional): If given, only this area is kept, expanded to whole pixels.
            ``(min_x, min_y, max_x, max_y)`` in the CRS of the tiles.
        x_shifts (Sequence[float] | None, optional): A horizontal shift for each tile, in the units of its CRS,
            used to place tiles beyond the antimeridian.

    Returns:
        tuple[np.ndarray, dict[str, Any], str]: The merged data with shape ``(1, height, width)``, its rasterio
            profile, and the imagery sources of the tiles.

    Raises:
        ValueError: If ``paths`` is empty.

    """
    if not paths:
        msg = "No tiles to merge."
        raise ValueError(msg)

    imagery_sources: set[str] = set()
    transforms = []
    for path in paths:
        with rasterio.open(path) as dataset:
            crs, dtype = dataset.crs, dataset.dtypes[0]
            transforms.append(dataset.transform)
            sources = dataset.tags().get(IMAGERY_SOURCES_TAG, "")
            imagery_sources.update(source.strip() for source in sources.split(",") if source.strip())

    finest = min(transforms, key=lambda t: abs(t.a))
    res = (abs(finest.a), abs(finest.e))
    if bounds is not None:
        bounds = snap_bounds(bounds, (finest.c, finest.f), res)

    nodata = default_nodata(np.dtype(dtype))
    mosaic, out_transform = _merge(paths, x_shifts, bounds=bounds, res=res, nodata=nodata)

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


def _crosses_world_edge(crs: object, bounds: BBox) -> bool:
    """Return True if a Web Mercator or geographic raster extends beyond the antimeridian."""
    crs = CRS.from_user_input(crs)
    if crs.is_geographic:
        half_world = 180.0
    elif crs == CRS.from_epsg(3857):
        half_world = WORLD_WIDTH / 2
    else:
        return False
    return bounds[0] < -half_world or bounds[2] > half_world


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

    src_bounds = array_bounds(height, width, src_transform)
    # Longitudes of a geographic CRS wrap at ±180°: a raster crossing the antimeridian is computed in the same
    # CRS with its prime meridian at 180°, then moved back, so that its longitudes go beyond 180°.
    work_crs, lon_offset = dst_crs, 0.0
    if dst_crs.is_geographic and _crosses_world_edge(src_crs, src_bounds):
        with warnings.catch_warnings():  # a geographic CRS loses nothing in a PROJ string
            warnings.simplefilter("ignore", UserWarning)
            proj4 = pyproj.CRS(dst_crs).to_proj4()
        work_crs, lon_offset = CRS.from_user_input(f"{proj4} +pm=180"), 180.0

    # GDAL suggests the resolution, but rounds the size of the grid, which can crop up to a pixel on an edge:
    # the grid is rebuilt so that it covers the whole footprint of the source.
    suggested, _, _ = calculate_default_transform(src_crs, work_crs, width, height, *src_bounds)
    res_x, res_y = abs(suggested.a), abs(suggested.e)
    left, bottom, right, top = transform_bounds(src_crs, work_crs, *src_bounds, densify_pts=21)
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
        dst_crs=work_crs,
        dst_nodata=nodata,
        resampling=resampling,
    )
    if lon_offset:
        dst_transform = from_origin(left + lon_offset, top, res_x, res_y)

    new_profile = {
        **profile,
        "crs": dst_crs,
        "transform": dst_transform,
        "height": dst_height,
        "width": dst_width,
        "nodata": nodata,
    }
    return destination, new_profile
