# Copyright (c) 2025 Titouan Le Gourrierec
"""Terrain analysis: slope, aspect and hillshade, computed with distances on the ground."""

import numpy as np
from pyproj import Geod, Transformer
from rasterio.transform import Affine


_GEOD = Geod(ellps="WGS84")


def pixel_sizes(transform: Affine, crs: object | None, height: int, width: int) -> tuple[np.ndarray, np.ndarray]:
    """
    Return the size of the pixels on the ground, row by row.

    Web Mercator meters and degrees do not have the same length everywhere: the distances between neighboring pixel
    centers are measured on the WGS84 ellipsoid, at the center column of each row.

    Args:
        transform (Affine): The transform of the raster.
        crs (object | None): Its CRS. Without CRS, the units are assumed to be meters.
        height (int): The number of rows.
        width (int): The number of columns.

    Returns:
        tuple[np.ndarray, np.ndarray]: The width and height of the pixels of each row, in meters, with shape
            ``(height, 1)``.

    """
    if crs is None:
        return np.full((height, 1), abs(transform.a)), np.full((height, 1), abs(transform.e))
    to_lonlat = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    rows = np.arange(height) + 0.5
    col = width / 2
    a, b, c, d, e, f = tuple(transform)[:6]

    def _lonlat(cols: np.ndarray | float, rows: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        lon, lat = to_lonlat.transform(c + a * cols + b * rows, f + d * cols + e * rows)
        return np.asarray(lon), np.asarray(lat)

    lon0, lat0 = _lonlat(col, rows)
    lon1, lat1 = _lonlat(col + 1, rows)
    lon2, lat2 = _lonlat(col, rows + 1)
    dx = np.asarray(_GEOD.inv(lon0, lat0, lon1, lat1)[2])
    dy = np.asarray(_GEOD.inv(lon0, lat0, lon2, lat2)[2])
    return dx.reshape(-1, 1), dy.reshape(-1, 1)


def gradient(elevation: np.ndarray, transform: Affine, crs: object | None) -> tuple[np.ndarray, np.ndarray]:
    """
    Return the rate of change of the elevation towards the east and towards the north.

    Args:
        elevation (np.ndarray): The elevation, as floats with NaN for missing values.
        transform (Affine): The transform of the raster (without rotation).
        crs (object | None): Its CRS.

    Returns:
        tuple[np.ndarray, np.ndarray]: The gradients towards the east and the north, in meters per meter.

    """
    height, width = elevation.shape
    if height < 2 or width < 2:  # noqa: PLR2004
        msg = "The raster must have at least 2 rows and 2 columns."
        raise ValueError(msg)
    dx, dy = pixel_sizes(transform, crs, height, width)
    d_row, d_col = np.gradient(elevation)
    # Columns go east if transform.a > 0; rows go south if transform.e < 0 (the usual case).
    east = d_col / dx * np.sign(transform.a)
    north = d_row / dy * np.sign(transform.e)
    return east, north


def slope(east: np.ndarray, north: np.ndarray, units: str = "degrees") -> np.ndarray:
    """
    Return the slope from the gradients.

    Args:
        east (np.ndarray): The gradient towards the east.
        north (np.ndarray): The gradient towards the north.
        units (str, optional): ``"degrees"`` (0 to 90) or ``"percent"`` (100 for 45°), by default "degrees".

    Returns:
        np.ndarray: The slope.

    """
    rise = np.hypot(east, north)
    if units == "percent":
        return 100 * rise
    if units == "degrees":
        return np.degrees(np.arctan(rise))
    msg = f"units must be 'degrees' or 'percent', got {units!r}."
    raise ValueError(msg)


def aspect(east: np.ndarray, north: np.ndarray) -> np.ndarray:
    """
    Return the direction the slopes face, in degrees clockwise from the north (90 for a slope facing east).

    Flat pixels have no aspect: NaN.
    """
    with np.errstate(invalid="ignore"):
        result = np.degrees(np.arctan2(-east, -north)) % 360
    result[(east == 0) & (north == 0)] = np.nan
    return result


def hillshade(east: np.ndarray, north: np.ndarray, azimuth: float = 315.0, altitude: float = 45.0) -> np.ndarray:
    """
    Return the illumination of the terrain by a distant light, between 0 (shadow) and 255 (facing the light).

    Args:
        east (np.ndarray): The gradient towards the east.
        north (np.ndarray): The gradient towards the north.
        azimuth (float, optional): The direction of the light, in degrees clockwise from the north, by default 315
            (north-west, the cartographic convention).
        altitude (float, optional): The height of the light above the horizon, in degrees, by default 45.

    Returns:
        np.ndarray: The illumination, as floats.

    """
    zenith = np.radians(90 - altitude)
    slope_rad = np.arctan(np.hypot(east, north))
    aspect_rad = np.arctan2(-east, -north)
    shade = np.cos(zenith) * np.cos(slope_rad) + np.sin(zenith) * np.sin(slope_rad) * np.cos(
        np.radians(azimuth) - aspect_rad
    )
    return 255 * np.clip(shade, 0, 1)
