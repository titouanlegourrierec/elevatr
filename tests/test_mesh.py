# Copyright (c) 2025 Titouan Le Gourrierec
"""Tests of the OBJ export."""

from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from elevatr import Raster
from elevatr._mesh import _perimeter, write_obj


MakeRaster = Callable[..., Raster]


def _read_obj(path: Path) -> dict[str, list[list[str]]]:
    elements: dict[str, list[list[str]]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        keyword, *values = line.split()
        elements.setdefault(keyword, []).append(values)
    return elements


def _vertex_index(token: str) -> int:
    return int(token.split("/", maxsplit=1)[0])


def test_perimeter_visits_each_border_cell_once() -> None:
    """The border is walked clockwise from the top-left corner."""
    border = _perimeter(3, 4)
    assert border.tolist() == [0, 1, 2, 3, 7, 11, 10, 9, 8, 4]
    assert len(set(border.tolist())) == 2 * (3 + 4) - 4


def test_surface_mesh(tmp_path: Path) -> None:
    """A surface has one vertex per pixel and one quad per cell."""
    elevation = np.arange(12, dtype=float).reshape(3, 4)
    path = tmp_path / "surface.obj"
    write_obj(elevation, path, z_factor=2.0)

    obj = _read_obj(path)
    assert len(obj["v"]) == 12
    assert len(obj["f"]) == 6
    assert "vt" not in obj
    assert "mtllib" not in obj
    # North up: the first row of the grid is at the top (largest y), and z is scaled.
    assert obj["v"][0] == ["0", "2", "0"]
    assert obj["v"][-1] == ["3", "0", "22"]
    # Faces only reference existing vertices.
    assert all(1 <= _vertex_index(token) <= 12 for face in obj["f"] for token in face)


def test_solid_mesh_only_has_walls_on_the_border(tmp_path: Path) -> None:
    """A solid adds one base vertex and one wall per border cell, and a single bottom face."""
    height, width = 30, 40
    path = tmp_path / "solid.obj"
    write_obj(np.random.default_rng(0).random((height, width)), path, z_factor=1.0, solid=True)

    obj = _read_obj(path)
    border = 2 * (height + width) - 4
    assert len(obj["v"]) == height * width + border
    assert len(obj["f"]) == (height - 1) * (width - 1) + border + 1
    bottom = obj["f"][-1]
    assert len(bottom) == border
    base_z = {float(vertex[2]) for vertex in obj["v"][height * width :]}
    assert len(base_z) == 1
    assert base_z.pop() < min(float(vertex[2]) for vertex in obj["v"][: height * width])


def test_solid_walls_face_outwards(tmp_path: Path) -> None:
    """The normal of each wall points away from the center of the model."""
    path = tmp_path / "solid.obj"
    write_obj(np.ones((5, 6)), path, z_factor=1.0, solid=True)
    obj = _read_obj(path)
    vertices = np.array([[float(c) for c in v] for v in obj["v"]])
    center = vertices[:30].mean(axis=0)

    walls = obj["f"][20:-1]
    assert len(walls) == 18
    for wall in walls:
        a, b, c = (vertices[_vertex_index(token) - 1] for token in wall[:3])
        normal = np.cross(b - a, c - b)
        assert np.dot(normal, a - center) > 0


def test_textured_mesh(tmp_path: Path) -> None:
    """The material is declared before use, with texture coordinates, and the texture path is relative."""
    texture = tmp_path / "textures" / "basemap.png"
    texture.parent.mkdir()
    texture.write_bytes(b"png")
    path = tmp_path / "model.obj"
    write_obj(np.zeros((3, 3)), path, z_factor=1.0, texture_path=texture)

    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[1] == "mtllib model.mtl"
    obj = _read_obj(path)
    assert len(obj["vt"]) == 9
    assert obj["vt"][0] == ["0.000000", "1.000000"]
    assert lines.index("usemtl material_0") < next(i for i, line in enumerate(lines) if line.startswith("f "))
    assert all(token.count("/") == 1 for face in obj["f"] for token in face)

    mtl = (tmp_path / "model.mtl").read_text(encoding="utf-8")
    assert "newmtl material_0" in mtl
    assert "map_Kd textures/basemap.png" in mtl


def test_too_small_grid_is_rejected(tmp_path: Path) -> None:
    """A mesh needs at least 2 x 2 pixels."""
    with pytest.raises(ValueError, match="at least 2x2"):
        write_obj(np.zeros((1, 5)), tmp_path / "x.obj", z_factor=1.0)


def test_raster_to_obj_scales_elevations_to_pixels(make_raster: MakeRaster, tmp_path: Path) -> None:
    """Z is the elevation divided by the ground width of a pixel, times zscale."""
    raster = make_raster(5, 5, nodata=-9999)
    raster.data[:] = 500
    raster.data[0, 0] = -9999  # nodata
    raster.data[0, 1] = -20  # below sea level
    path = tmp_path / "model.obj"

    raster.to_obj(path, zscale=2.0, clip_zero=True)

    z = [float(vertex[2]) for vertex in _read_obj(path)["v"]]
    assert z[0] == 0  # nodata
    assert z[1] == 0  # clipped to sea level
    pixel_width, _ = raster._pixel_ground_size()
    assert z[2] == pytest.approx(500 * 2.0 / pixel_width, rel=1e-5)


def test_raster_to_obj_keeps_negative_values_by_default(make_raster: MakeRaster, tmp_path: Path) -> None:
    """Without clip_zero, values below sea level are kept."""
    raster = make_raster(3, 3)
    raster.data[:] = -100
    raster.to_obj(tmp_path / "model.obj")
    z = [float(vertex[2]) for vertex in _read_obj(tmp_path / "model.obj")["v"]]
    assert all(value < 0 for value in z)
