# Copyright (c) 2025 Titouan Le Gourrierec
"""Helpers shared by the tests."""

from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_bounds, from_origin


WORLD_HALF_SIZE = 20037508.342789244
TILE_PIXELS = 16


def tile_bounds(zoom: int, x: int, y: int) -> tuple[float, float, float, float]:
    """Return the Web Mercator bounds of a tile."""
    size = 2 * WORLD_HALF_SIZE / 2**zoom
    west = -WORLD_HALF_SIZE + x * size
    north = WORLD_HALF_SIZE - y * size
    return west, north - size, west + size, north


def write_tile(
    path: Path,
    zoom: int,
    x: int,
    y: int,
    *,
    sources: str | None = "gmted",
    value: int | None = None,
) -> Path:
    """Write a synthetic terrain tile: int16, nodata -32768, like the real ones but much smaller."""
    if value is None:
        data = (np.arange(TILE_PIXELS * TILE_PIXELS).reshape(TILE_PIXELS, TILE_PIXELS) + 100 * x).astype(np.int16)
    else:
        data = np.full((TILE_PIXELS, TILE_PIXELS), value, dtype=np.int16)
    transform = from_bounds(*tile_bounds(zoom, x, y), TILE_PIXELS, TILE_PIXELS)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=TILE_PIXELS,
        height=TILE_PIXELS,
        count=1,
        dtype="int16",
        crs="EPSG:3857",
        transform=transform,
        nodata=-32768,
    ) as dst:
        dst.write(data, 1)
        if sources is not None:
            dst.update_tags(imagery_sources=sources)
    return path


def write_copernicus_tile(
    folder: Path,
    lon: int,
    lat: int,
    *,
    pixels_per_degree: int = 12,
    width_divisor: int = 1,
) -> Path:
    """
    Write a synthetic Copernicus DEM tile: float32, no nodata, 1° x 1° with pixel centers on the degree lines.

    The value of a pixel is ``1000 * lat + 10 * lon + row / pixels_per_degree``, so that tiles and rows can be told
    apart.
    """
    height, width = pixels_per_degree, pixels_per_degree // width_divisor
    res_x, res_y = 1 / width, 1 / height
    rows = np.arange(height, dtype=np.float32)[:, np.newaxis] / pixels_per_degree
    data = np.broadcast_to(1000 * lat + 10 * lon + rows, (height, width)).astype(np.float32)
    path = folder / f"cop_{lon}_{lat}.tif"
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=width,
        height=height,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=from_origin(lon - res_x / 2, lat + 1 + res_y / 2, res_x, res_y),
    ) as dst:
        dst.write(data, 1)
    return path
