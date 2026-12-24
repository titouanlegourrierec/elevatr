# Copyright (c) 2025 Titouan Le Gourrierec
"""Tests of the parsing of geometries, points, lines and GPX files."""

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from elevatr._geometry import (
    coordinates,
    geometry_bounds,
    lines,
    parse_lines,
    parse_points,
    polygons,
    read_gpx,
    to_geometry,
    transform_geometry,
)


SQUARE = {"type": "Polygon", "coordinates": [[(0, 0), (2, 0), (2, 1), (0, 1), (0, 0)]]}
LINE = {"type": "LineString", "coordinates": [(0, 0), (1, 1, 50.0), (2, 0)]}


class GeoInterface:
    """An object exposing a geometry like shapely does."""

    def __init__(self, geo: dict[str, Any]) -> None:
        self.__geo_interface__ = geo


class FakeGeoDataFrame(GeoInterface):
    """An object with a CRS and to_crs, like a GeoPandas GeoDataFrame."""

    def __init__(self, geo: dict[str, Any], crs: str) -> None:
        super().__init__(geo)
        self.crs = crs
        self.converted_to: object = None

    def to_crs(self, crs: object) -> "FakeGeoDataFrame":
        self.converted_to = crs
        return self


def test_to_geometry_reads_geojson_and_geo_interfaces() -> None:
    """Dictionaries, features, collections and __geo_interface__ objects become plain geometries."""
    assert to_geometry(SQUARE) == SQUARE
    assert to_geometry(GeoInterface(SQUARE)) == SQUARE
    assert to_geometry({"type": "Feature", "properties": {}, "geometry": SQUARE}) == SQUARE

    collection = to_geometry(
        {
            "type": "FeatureCollection",
            "features": [
                {"type": "Feature", "geometry": SQUARE},
                {"type": "Feature", "geometry": None},  # GeoPandas writes None for missing geometries
            ],
        }
    )
    assert collection == {
        "type": "GeometryCollection",
        "geometries": [SQUARE, {"type": "GeometryCollection", "geometries": []}],
    }


def test_to_geometry_converts_geodataframes_to_wgs84() -> None:
    """Objects with a CRS and to_crs are converted to EPSG:4326 first."""
    frame = FakeGeoDataFrame(SQUARE, crs="EPSG:2154")
    assert to_geometry(frame) == SQUARE
    assert frame.converted_to == 4326


@pytest.mark.parametrize("value", ["POLYGON ((0 0, 1 1))", [0, 0, 1, 1], {"no": "type"}, {"type": "Circle"}])
def test_to_geometry_rejects_other_objects(value: object) -> None:
    """Anything that is not a GeoJSON geometry raises a TypeError."""
    with pytest.raises(TypeError):
        to_geometry(value)


def test_coordinates_and_bounds() -> None:
    """Every position is collected, third coordinates are dropped."""
    collection = {"type": "GeometryCollection", "geometries": [SQUARE, LINE, {"type": "Point", "coordinates": (5, 6)}]}
    assert coordinates(collection).shape == (9, 2)
    assert geometry_bounds(collection) == (0.0, 0.0, 5.0, 6.0)
    with pytest.raises(ValueError, match="empty"):
        geometry_bounds({"type": "GeometryCollection", "geometries": []})


def test_polygons_and_lines() -> None:
    """Polygons and lines are extracted from collections; empty lines are skipped."""
    multi = {"type": "MultiLineString", "coordinates": [[(0, 0), (1, 0)], []]}
    collection = {"type": "GeometryCollection", "geometries": [SQUARE, LINE, multi]}
    assert polygons(collection) == [SQUARE]
    parts = lines(collection)
    assert [part.shape for part in parts] == [(3, 2), (2, 2)]
    assert lines({"type": "LineString", "coordinates": []}) == []


def test_transform_geometry_keeps_the_structure() -> None:
    """Each position is transformed, holes and parts included."""
    polygon = {
        "type": "MultiPolygon",
        "coordinates": [[[(0, 0), (4, 0), (4, 4), (0, 0)], [(1, 1), (2, 1), (2, 2), (1, 1)]]],
    }
    moved = transform_geometry(polygon, lambda x, y: (x + 10, y * 2))
    assert moved["coordinates"][0][1][1] == [12.0, 2.0]
    assert transform_geometry({"type": "Point", "coordinates": (1, 2)}, lambda x, y: (x, -y)) == {
        "type": "Point",
        "coordinates": [1.0, -2.0],
    }
    collection = transform_geometry({"type": "GeometryCollection", "geometries": [LINE]}, lambda x, y: (x, y))
    assert collection["geometries"][0]["coordinates"] == [[0.0, 0.0], [1.0, 1.0], [2.0, 0.0]]


@pytest.mark.parametrize(
    ("points", "expected"),
    [
        ((6.86, 45.83), [[6.86, 45.83]]),
        ([(1, 2), (3, 4)], [[1, 2], [3, 4]]),
        (np.array([[1.0, 2.0]]), [[1, 2]]),
        ({"type": "MultiPoint", "coordinates": [(1, 2), (3, 4)]}, [[1, 2], [3, 4]]),
    ],
)
def test_parse_points(points: object, expected: list[list[float]]) -> None:
    """Pairs, sequences of pairs, arrays and geometries are accepted."""
    np.testing.assert_array_equal(parse_points(points), expected)


@pytest.mark.parametrize(
    ("points", "error", "match"),
    [
        ([], ValueError, "shape"),
        ([(1, 2, 3)], ValueError, "shape"),
        ([("a", "b")], TypeError, "points must be"),
        ([(200, 0)], ValueError, "Longitudes"),
        ([(0, float("nan"))], ValueError, "finite"),
        ({"type": "GeometryCollection", "geometries": []}, ValueError, "No points"),
    ],
)
def test_parse_points_rejects_invalid_input(points: object, error: type[Exception], match: str) -> None:
    """Invalid points raise an error that says what is expected."""
    with pytest.raises(error, match=match):
        parse_points(points)


GPX = """<?xml version="1.0"?>
<gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1">
  <trk><trkseg>
    <trkpt lat="45.0" lon="6.0"><ele>1000</ele></trkpt>
    <trkpt lat="45.1" lon="6.1"/>
  </trkseg></trk>
  <rte><rtept lat="46" lon="7"/><rtept lat="46.5" lon="7.5"/></rte>
</gpx>
"""


def test_read_gpx(tmp_path: Path) -> None:
    """Track segments and routes are read, with or without a namespace."""
    path = tmp_path / "track.gpx"
    path.write_text(GPX)
    parts = read_gpx(path)
    np.testing.assert_array_equal(parts[0], [[6.0, 45.0], [6.1, 45.1]])
    np.testing.assert_array_equal(parts[1], [[7.0, 46.0], [7.5, 46.5]])

    plain = tmp_path / "plain.gpx"
    plain.write_text('<gpx><trk><trkseg><trkpt lat="1" lon="2"/></trkseg></trk></gpx>')
    np.testing.assert_array_equal(read_gpx(plain)[0], [[2.0, 1.0]])

    empty = tmp_path / "empty.gpx"
    empty.write_text("<gpx><wpt lat='1' lon='2'/></gpx>")
    with pytest.raises(ValueError, match="No track or route"):
        read_gpx(empty)


def test_parse_lines(tmp_path: Path) -> None:
    """GPX files, geometries and arrays of vertices are accepted."""
    path = tmp_path / "track.gpx"
    path.write_text(GPX)
    assert len(parse_lines(path)) == 2
    assert len(parse_lines(str(path))) == 2
    assert parse_lines(LINE)[0].shape == (3, 2)
    assert parse_lines([(0, 0), (1, 1)])[0].shape == (2, 2)

    with pytest.raises(ValueError, match="at least 2 vertices"):
        parse_lines([(0, 0)])
    with pytest.raises(TypeError, match="no LineString"):
        parse_lines(SQUARE)
