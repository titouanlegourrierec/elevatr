# Copyright (c) 2025 Titouan Le Gourrierec
"""
Parsing of geometries given by the user.

Geometries can be GeoJSON dictionaries or any object with a ``__geo_interface__``: shapely geometries, GeoPandas
GeoDataFrames and GeoSeries, and many others. No geometry library is needed.
"""

import numbers
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, cast
from xml.etree import ElementTree as ET

import numpy as np

from ._validation import BBox


GeoJSON = dict[str, Any]

_GEOMETRY_TYPES = {
    "Point",
    "MultiPoint",
    "LineString",
    "MultiLineString",
    "Polygon",
    "MultiPolygon",
    "GeometryCollection",
}
_POLYGON_TYPES = {"Polygon", "MultiPolygon"}
_LINE_TYPES = {"LineString", "MultiLineString"}


def _is_number(value: object) -> bool:
    return isinstance(value, numbers.Real) and not isinstance(value, bool)


def is_geometry(obj: object) -> bool:
    """Return True if ``obj`` is a GeoJSON dictionary or has a ``__geo_interface__``."""
    return hasattr(obj, "__geo_interface__") or (isinstance(obj, dict) and "type" in obj)


def to_geometry(obj: object) -> GeoJSON:
    """
    Convert a geometry-like object to a GeoJSON geometry in WGS84 (EPSG:4326).

    Features are reduced to their geometry, and feature collections to a geometry collection. Objects with a
    ``to_crs`` method and a ``crs`` (GeoPandas) are first converted to WGS84; other geometries are assumed to be in
    WGS84 already.

    Args:
        obj (object): A GeoJSON dictionary, or an object with a ``__geo_interface__``.

    Returns:
        GeoJSON: A GeoJSON geometry.

    Raises:
        TypeError: If ``obj`` is not a geometry.

    """
    if hasattr(obj, "to_crs") and getattr(obj, "crs", None) is not None:
        obj = obj.to_crs(4326)  # ty: ignore[call-non-callable]
    if obj is None:  # a feature without geometry
        return {"type": "GeometryCollection", "geometries": []}
    interface = getattr(obj, "__geo_interface__", obj)
    if not isinstance(interface, dict) or "type" not in interface:
        msg = "Expected a GeoJSON dictionary or an object with a __geo_interface__ (shapely, GeoPandas...)."
        raise TypeError(msg)
    geo = cast("GeoJSON", interface)

    kind = geo["type"]
    if kind == "Feature":
        return to_geometry(geo.get("geometry"))
    if kind == "FeatureCollection":
        return {"type": "GeometryCollection", "geometries": [to_geometry(f) for f in geo["features"]]}
    if kind == "GeometryCollection":
        return {"type": "GeometryCollection", "geometries": [to_geometry(g) for g in geo["geometries"]]}
    if kind not in _GEOMETRY_TYPES:
        msg = f"Unsupported GeoJSON type: {kind!r}."
        raise TypeError(msg)
    return {"type": kind, "coordinates": geo["coordinates"]}


def _iter_geometries(geometry: GeoJSON) -> Iterator[GeoJSON]:
    if geometry["type"] == "GeometryCollection":
        for child in geometry["geometries"]:
            yield from _iter_geometries(child)
    else:
        yield geometry


def _iter_positions(coordinates: Any) -> Iterator[tuple[float, float]]:  # noqa: ANN401
    if len(coordinates) > 0 and _is_number(coordinates[0]):
        yield float(coordinates[0]), float(coordinates[1])
    else:
        for child in coordinates:
            yield from _iter_positions(child)


def coordinates(geometry: GeoJSON) -> np.ndarray:
    """
    Return every position of a geometry.

    Args:
        geometry (GeoJSON): A GeoJSON geometry.

    Returns:
        np.ndarray: The ``(lon, lat)`` positions, with shape ``(n, 2)``.

    """
    positions = [p for g in _iter_geometries(geometry) for p in _iter_positions(g["coordinates"])]
    return np.array(positions, dtype=np.float64).reshape(-1, 2)


def geometry_bounds(geometry: GeoJSON) -> BBox:
    """
    Return the bounding box of a geometry.

    Args:
        geometry (GeoJSON): A GeoJSON geometry.

    Returns:
        BBox: ``(min_lon, min_lat, max_lon, max_lat)``.

    Raises:
        ValueError: If the geometry is empty.

    """
    positions = coordinates(geometry)
    if len(positions) == 0:
        msg = "The geometry is empty."
        raise ValueError(msg)
    (min_lon, min_lat), (max_lon, max_lat) = positions.min(axis=0), positions.max(axis=0)
    return float(min_lon), float(min_lat), float(max_lon), float(max_lat)


def polygons(geometry: GeoJSON) -> list[GeoJSON]:
    """Return the polygons and multipolygons of a geometry."""
    return [g for g in _iter_geometries(geometry) if g["type"] in _POLYGON_TYPES]


def lines(geometry: GeoJSON) -> list[np.ndarray]:
    """Return the vertices of each line of a geometry, as ``(n, 2)`` arrays."""
    result = []
    for g in _iter_geometries(geometry):
        if g["type"] == "LineString":
            result.append(g["coordinates"])
        elif g["type"] == "MultiLineString":
            result.extend(g["coordinates"])
    return [np.array([p[:2] for p in part], dtype=np.float64).reshape(-1, 2) for part in result if len(part) > 0]


def transform_geometry(geometry: GeoJSON, func: Callable[[np.ndarray, np.ndarray], tuple[Any, Any]]) -> GeoJSON:
    """
    Apply a coordinate transformation to every position of a geometry.

    Args:
        geometry (GeoJSON): A GeoJSON geometry.
        func (Callable): Takes arrays of x and y, returns the transformed arrays.

    Returns:
        GeoJSON: The transformed geometry.

    """

    def _transform(coords: Any) -> Any:  # noqa: ANN401
        if len(coords) > 0 and _is_number(coords[0]):
            x, y = func(np.array([coords[0]]), np.array([coords[1]]))
            return [float(np.asarray(x)[0]), float(np.asarray(y)[0])]
        if len(coords) > 0 and len(coords[0]) > 0 and _is_number(coords[0][0]):  # a list of positions
            values = np.array([position[:2] for position in coords], dtype=np.float64)
            x, y = func(values[:, 0], values[:, 1])
            return np.column_stack([x, y]).tolist()
        return [_transform(child) for child in coords]

    if geometry["type"] == "GeometryCollection":
        return {
            "type": "GeometryCollection",
            "geometries": [transform_geometry(g, func) for g in geometry["geometries"]],
        }
    return {"type": geometry["type"], "coordinates": _transform(geometry["coordinates"])}


def parse_points(points: object) -> np.ndarray:
    """
    Parse points given by the user.

    Args:
        points (object): A ``(lon, lat)`` pair, a sequence of pairs, an array of shape ``(n, 2)``, or a geometry
            (all its positions are used).

    Returns:
        np.ndarray: The ``(lon, lat)`` positions, with shape ``(n, 2)``.

    Raises:
        TypeError: If the points cannot be parsed.
        ValueError: If a coordinate is out of range.

    """
    if is_geometry(points):
        array = coordinates(to_geometry(points))
    else:
        try:
            array = np.asarray(points, dtype=np.float64)
        except (TypeError, ValueError) as e:
            msg = "points must be a (lon, lat) pair, a sequence of pairs, an (n, 2) array, or a geometry."
            raise TypeError(msg) from e
        if array.ndim == 1 and array.shape == (2,):
            array = array.reshape(1, 2)
        if array.ndim != 2 or array.shape[1] != 2:  # noqa: PLR2004
            msg = f"points must have shape (n, 2) with (lon, lat) pairs, got shape {array.shape}."
            raise ValueError(msg)

    if len(array) == 0:
        msg = "No points given."
        raise ValueError(msg)
    if not np.isfinite(array).all():
        msg = "Coordinates must be finite numbers."
        raise ValueError(msg)
    if (np.abs(array[:, 0]) > 180).any() or (np.abs(array[:, 1]) > 90).any():  # noqa: PLR2004
        msg = "Longitudes must be between -180 and 180, and latitudes between -90 and 90."
        raise ValueError(msg)
    return array


def read_gpx(path: str | Path) -> list[np.ndarray]:
    """
    Read the tracks and routes of a GPX file.

    Args:
        path (str | Path): The GPX file.

    Returns:
        list[np.ndarray]: The ``(lon, lat)`` vertices of each track segment and route.

    Raises:
        ValueError: If the file has no track or route.

    """
    root = ET.parse(path).getroot()  # noqa: S314 - local file chosen by the user
    namespace = root.tag.split("}")[0] + "}" if root.tag.startswith("{") else ""
    result = []
    for container, point in (("trkseg", "trkpt"), ("rte", "rtept")):
        for element in root.iter(f"{namespace}{container}"):
            vertices = [(float(p.attrib["lon"]), float(p.attrib["lat"])) for p in element.iter(f"{namespace}{point}")]
            if vertices:
                result.append(np.array(vertices, dtype=np.float64))
    if not result:
        msg = f"No track or route found in {path}."
        raise ValueError(msg)
    return result


def parse_lines(line: object) -> list[np.ndarray]:
    """
    Parse lines given by the user.

    Args:
        line (object): A path to a GPX file, a sequence of ``(lon, lat)`` vertices, an array of shape ``(n, 2)``, or
            a (multi)line geometry.

    Returns:
        list[np.ndarray]: The ``(lon, lat)`` vertices of each line.

    Raises:
        TypeError: If the input cannot be parsed.
        ValueError: If a line has fewer than 2 vertices.

    """
    if isinstance(line, (str, Path)):
        parts = read_gpx(line)
    elif is_geometry(line):
        parts = lines(to_geometry(line))
        if not parts:
            msg = "The geometry has no LineString or MultiLineString."
            raise TypeError(msg)
    else:
        parts = [parse_points(line)]

    for part in parts:
        if len(part) < 2:  # noqa: PLR2004
            msg = "A line needs at least 2 vertices."
            raise ValueError(msg)
        parse_points(part)  # validates the ranges
    return parts
