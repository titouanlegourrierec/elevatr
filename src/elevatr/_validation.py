# Copyright (c) 2025 Titouan Le Gourrierec
"""Validation of user inputs."""

import math
import numbers
from collections.abc import Sequence

from rasterio import CRS
from rasterio.errors import CRSError
from rasterio.warp import Resampling


MIN_ZOOM, MAX_ZOOM = 0, 14
MIN_LATITUDE, MAX_LATITUDE = -90.0, 90.0
MIN_LONGITUDE, MAX_LONGITUDE = -180.0, 180.0
BBOX_LENGTH = 4

BBox = tuple[float, float, float, float]


def validate_bbox(locations: Sequence[float]) -> BBox:
    """
    Check a bounding box and return it as a tuple of floats.

    Args:
        locations (Sequence[float]): ``(min_lon, min_lat, max_lon, max_lat)`` in WGS84 (EPSG:4326).

    Returns:
        BBox: The bounding box as a tuple of 4 floats.

    Raises:
        TypeError: If ``locations`` is not a sequence of 4 numbers.
        ValueError: If a coordinate is out of range, if the box is empty, or if min_lat is not smaller than
            max_lat. ``min_lon > max_lon`` is allowed: the box crosses the antimeridian.

    """
    if isinstance(locations, (str, bytes)) or not isinstance(locations, Sequence):
        msg = "locations must be a sequence of 4 numbers: (min_lon, min_lat, max_lon, max_lat)."
        raise TypeError(msg)
    if len(locations) != BBOX_LENGTH:
        msg = f"locations must contain 4 numbers (min_lon, min_lat, max_lon, max_lat), got {len(locations)}."
        raise ValueError(msg)
    if not all(isinstance(value, numbers.Real) and not isinstance(value, bool) for value in locations):
        msg = "locations must contain only numbers."
        raise TypeError(msg)

    min_lon, min_lat, max_lon, max_lat = (float(value) for value in locations)
    if not all(math.isfinite(value) for value in (min_lon, min_lat, max_lon, max_lat)):
        msg = "locations must contain only finite numbers."
        raise ValueError(msg)
    if not (MIN_LONGITUDE <= min_lon <= MAX_LONGITUDE and MIN_LONGITUDE <= max_lon <= MAX_LONGITUDE):
        msg = f"Longitudes must be between {MIN_LONGITUDE} and {MAX_LONGITUDE}."
        raise ValueError(msg)
    if not (MIN_LATITUDE <= min_lat <= MAX_LATITUDE and MIN_LATITUDE <= max_lat <= MAX_LATITUDE):
        msg = f"Latitudes must be between {MIN_LATITUDE} and {MAX_LATITUDE}."
        raise ValueError(msg)
    if min_lon == max_lon:
        msg = f"min_lon and max_lon must be different, got {min_lon}."
        raise ValueError(msg)
    if min_lat >= max_lat:
        msg = f"min_lat ({min_lat}) must be smaller than max_lat ({max_lat})."
        raise ValueError(msg)

    return min_lon, min_lat, max_lon, max_lat


def validate_zoom(zoom: int) -> int:
    """
    Check a zoom level.

    Args:
        zoom (int): The zoom level.

    Returns:
        int: The zoom level as a Python int.

    Raises:
        TypeError: If ``zoom`` is not an integer.
        ValueError: If ``zoom`` is not between ``MIN_ZOOM`` and ``MAX_ZOOM``.

    """
    if not isinstance(zoom, numbers.Integral) or isinstance(zoom, bool):
        msg = f"zoom must be an integer between {MIN_ZOOM} and {MAX_ZOOM}."
        raise TypeError(msg)
    if not MIN_ZOOM <= zoom <= MAX_ZOOM:
        msg = f"zoom must be an integer between {MIN_ZOOM} and {MAX_ZOOM}, got {zoom}."
        raise ValueError(msg)
    return int(zoom)


def validate_resolution(resolution: float) -> float:
    """
    Check a resolution in meters.

    Args:
        resolution (float): The resolution.

    Returns:
        float: The resolution as a Python float.

    Raises:
        TypeError: If ``resolution`` is not a number.
        ValueError: If ``resolution`` is not a positive finite number.

    """
    if not isinstance(resolution, numbers.Real) or isinstance(resolution, bool):
        msg = f"resolution must be a number of meters, got {type(resolution).__name__}."
        raise TypeError(msg)
    if not math.isfinite(resolution) or resolution <= 0:
        msg = f"resolution must be a positive number of meters, got {resolution}."
        raise ValueError(msg)
    return float(resolution)


def validate_crs(crs: object) -> CRS:
    """
    Parse a coordinate reference system.

    Args:
        crs (object): Anything rasterio understands: ``"EPSG:4326"``, an EPSG code, a WKT or PROJ string, a
            ``rasterio.crs.CRS`` or a ``pyproj.CRS``.

    Returns:
        CRS: The parsed CRS.

    Raises:
        ValueError: If the CRS is invalid.

    """
    try:
        return CRS.from_user_input(crs)
    except (CRSError, TypeError, ValueError) as e:
        msg = f"Invalid CRS: {crs}"
        raise ValueError(msg) from e


def validate_resampling(resampling: str) -> Resampling:
    """
    Parse a resampling method name.

    Args:
        resampling (str): A method of ``rasterio.enums.Resampling``, such as ``"nearest"`` or ``"bilinear"``.

    Returns:
        Resampling: The resampling method.

    Raises:
        ValueError: If the method does not exist.

    """
    try:
        return Resampling[resampling]
    except KeyError as e:
        msg = f"Invalid resampling method: {resampling}. Valid options are {[r.name for r in Resampling]}."
        raise ValueError(msg) from e


def validate_bool(value: object, name: str) -> bool:
    """
    Check that a value is a boolean.

    Args:
        value (object): The value to check.
        name (str): The name of the argument, used in the error message.

    Returns:
        bool: The value.

    Raises:
        TypeError: If the value is not a boolean.

    """
    if not isinstance(value, bool):
        msg = f"{name} must be a boolean."
        raise TypeError(msg)
    return value
