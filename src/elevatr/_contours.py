# Copyright (c) 2025 Titouan Le Gourrierec
"""Contour lines of a raster, as GeoJSON."""

import math
import numbers
from collections.abc import Sequence
from typing import Any

import numpy as np
from contourpy import LineType, contour_generator
from matplotlib.ticker import MaxNLocator
from rasterio.transform import Affine


def contour_levels(data: np.ndarray, interval: float | None, levels: Sequence[float] | None) -> list[float]:
    """
    Return the elevations of the contour lines.

    Args:
        data (np.ndarray): The elevation, with NaN for missing values.
        interval (float | None): The spacing of the lines: multiples of it within the range of the data.
        levels (Sequence[float] | None): The elevations of the lines, instead of ``interval``.

    Returns:
        list[float]: The levels, sorted. With neither ``interval`` nor ``levels``, about 10 round values.

    Raises:
        TypeError: If ``interval`` or ``levels`` are not numbers.
        ValueError: If both are given, or if ``interval`` is not positive.

    """
    if interval is not None and levels is not None:
        msg = "Give either interval or levels, not both."
        raise ValueError(msg)
    if levels is not None:
        if isinstance(levels, (str, bytes)) or not all(
            isinstance(level, numbers.Real) and not isinstance(level, bool) for level in levels
        ):
            msg = "levels must be a sequence of numbers."
            raise TypeError(msg)
        return sorted(float(level) for level in levels)

    finite = data[np.isfinite(data)]
    if finite.size == 0:
        return []
    low, high = float(finite.min()), float(finite.max())
    if interval is None:
        return [float(level) for level in MaxNLocator(nbins=10).tick_values(low, high) if low <= level <= high]
    if isinstance(interval, bool) or not isinstance(interval, numbers.Real):
        msg = f"interval must be a number, got {interval!r}."
        raise TypeError(msg)
    if not interval > 0:
        msg = f"interval must be positive, got {interval}."
        raise ValueError(msg)
    first, last = math.ceil(low / interval), math.floor(high / interval)
    return [float(k * interval) for k in range(first, last + 1)]


def contour_lines(data: np.ndarray, transform: Affine, levels: Sequence[float]) -> dict[float, list[np.ndarray]]:
    """
    Trace contour lines.

    Args:
        data (np.ndarray): The elevation, with NaN for missing values: lines stop at missing pixels.
        transform (Affine): The transform of the raster, without rotation.
        levels (Sequence[float]): The elevations of the lines.

    Returns:
        dict[float, list[np.ndarray]]: For each level with at least one line, the ``(x, y)`` vertices of its lines,
            in the CRS of the raster.

    Raises:
        ValueError: If the transform has a rotation.

    """
    if transform.b != 0 or transform.d != 0:
        msg = "Contour lines need a raster without rotation."
        raise ValueError(msg)
    height, width = data.shape
    x = transform.c + transform.a * (np.arange(width) + 0.5)
    y = transform.f + transform.e * (np.arange(height) + 0.5)
    # contourpy expects increasing coordinates.
    if transform.a < 0:
        x, data = x[::-1], data[:, ::-1]
    if transform.e < 0:
        y, data = y[::-1], data[::-1]
    generator = contour_generator(x=x, y=y, z=np.ma.masked_invalid(data), line_type=LineType.Separate)
    result: dict[float, list[np.ndarray]] = {}
    for level in levels:
        # With LineType.Separate, lines() returns one (n, 2) array per line.
        lines = [np.asarray(line) for line in generator.lines(level) if len(line) >= 2]  # noqa: PLR2004
        if lines:
            result[float(level)] = lines
    return result


def to_feature_collection(lines: dict[float, list[np.ndarray]], transform_xy: Any | None = None) -> dict[str, Any]:  # noqa: ANN401
    """
    Turn contour lines into a GeoJSON FeatureCollection, with one MultiLineString per level.

    Args:
        lines (dict[float, list[np.ndarray]]): The lines of each level.
        transform_xy (Any | None, optional): A function converting arrays of x and y to the output CRS.

    Returns:
        dict[str, Any]: The FeatureCollection; each feature has an ``elevation`` property.

    """
    features = []
    for level, parts in lines.items():
        coordinates = []
        for part in parts:
            xs, ys = (part[:, 0], part[:, 1]) if transform_xy is None else transform_xy(part[:, 0], part[:, 1])
            coordinates.append(np.column_stack([xs, ys]).round(7).tolist())
        features.append(
            {
                "type": "Feature",
                "properties": {"elevation": level},
                "geometry": {"type": "MultiLineString", "coordinates": coordinates},
            }
        )
    return {"type": "FeatureCollection", "features": features}
