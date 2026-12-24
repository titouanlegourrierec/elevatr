# Copyright (c) 2025 Titouan Le Gourrierec
"""Tests of the STL, glTF, Cloud Optimized GeoTIFF and xarray exports."""

import json
import math
import struct
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest
import rasterio
import rasterio.transform

from elevatr import Raster
from elevatr._export import triangle_normals, vertex_normals, write_glb, write_stl
from elevatr._mesh import build_mesh


MakeRaster = Callable[..., Raster]


def _signed_volume(vertices: np.ndarray, triangles: np.ndarray) -> float:
    p0, p1, p2 = vertices[triangles[:, 0]], vertices[triangles[:, 1]], vertices[triangles[:, 2]]
    return float(np.einsum("ij,ij->i", p0, np.cross(p1, p2)).sum() / 6)


def _read_stl(path: Path) -> tuple[np.ndarray, np.ndarray]:
    content = path.read_bytes()
    (count,) = struct.unpack("<I", content[80:84])
    assert len(content) == 84 + 50 * count
    records = np.frombuffer(content[84:], dtype=np.uint8).reshape(count, 50)
    values = records[:, :48].copy().view("<f4")  # the 2 last bytes are the attribute count
    return values[:, :3], values[:, 3:].reshape(-1, 3, 3)


def _read_glb(path: Path) -> tuple[dict, bytes]:
    content = path.read_bytes()
    magic, version, length = struct.unpack("<III", content[:12])
    assert (magic, version, length) == (0x46546C67, 2, len(content))
    json_length, json_type = struct.unpack("<II", content[12:20])
    assert json_type == 0x4E4F534A
    document = json.loads(content[20 : 20 + json_length])
    bin_length, bin_type = struct.unpack("<II", content[20 + json_length : 28 + json_length])
    assert bin_type == 0x004E4942
    assert length % 4 == 0
    return document, content[28 + json_length : 28 + json_length + bin_length]


# ------------------------------------------------------------------ meshes


def test_surface_mesh() -> None:
    """A surface has one vertex per pixel and two triangles per cell, facing up."""
    elevation = np.arange(12, dtype=float).reshape(3, 4)
    vertices, triangles = build_mesh(elevation, z_factor=2)
    assert vertices.shape == (12, 3)
    assert triangles.shape == (2 * 2 * 3, 3)
    assert vertices[0].tolist() == [0, 2, 0]  # top-left pixel, north up
    assert vertices[-1].tolist() == [3, 0, 22]
    assert (triangle_normals(vertices, triangles)[:, 2] > 0).all()


@pytest.mark.parametrize("shape", [(2, 2), (3, 5), (6, 4)])
def test_solid_mesh_is_watertight(shape: tuple[int, int]) -> None:
    """Every edge of a solid is shared by two triangles in opposite directions, and normals point outwards."""
    elevation = np.random.default_rng(0).random(shape) * 5
    vertices, triangles = build_mesh(elevation, z_factor=1, solid=True)
    edges = np.concatenate([triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]])
    directed = {tuple(edge) for edge in edges.tolist()}
    assert len(directed) == len(edges)  # no edge used twice in the same direction
    assert all((b, a) in directed for a, b in directed)
    assert _signed_volume(vertices, triangles) > 0


def test_mesh_needs_two_by_two_pixels() -> None:
    """A single row cannot be meshed."""
    with pytest.raises(ValueError, match="at least 2x2"):
        build_mesh(np.zeros((1, 5)), z_factor=1)


def test_missing_values_become_zero() -> None:
    """NaN elevations are written as 0."""
    vertices, _ = build_mesh(np.array([[np.nan, 1], [2, 3]]), z_factor=1)
    assert np.isfinite(vertices).all()
    assert vertices[0, 2] == 0


def test_vertex_normals_of_a_flat_surface() -> None:
    """On flat ground, every normal points up."""
    vertices, triangles = build_mesh(np.zeros((3, 3)), z_factor=1)
    np.testing.assert_allclose(vertex_normals(vertices, triangles), np.tile([0, 0, 1], (9, 1)))


# ------------------------------------------------------------------ STL


def test_write_stl(tmp_path: Path) -> None:
    """The binary STL holds every triangle with its unit normal."""
    vertices, triangles = build_mesh(np.random.default_rng(1).random((4, 4)), z_factor=1, solid=True)
    path = tmp_path / "model.stl"
    write_stl(vertices, triangles, path)
    normals, corners = _read_stl(path)
    assert len(normals) == len(triangles)
    np.testing.assert_allclose(corners, vertices[triangles], rtol=1e-6)
    np.testing.assert_allclose(np.linalg.norm(normals, axis=1), 1, rtol=1e-5)


def test_raster_to_stl(make_raster: MakeRaster, tmp_path: Path) -> None:
    """Raster.to_stl writes a solid in meters, standing on z = 0, or scaled to a width in millimeters."""
    raster = make_raster(height=10, width=20)
    path = tmp_path / "model.stl"
    raster.to_stl(path)
    _, corners = _read_stl(path)
    points = corners.reshape(-1, 3)
    assert points[:, 2].min() == pytest.approx(0)
    pixel_width, _ = raster._pixel_ground_size()
    assert np.ptp(points[:, 0]) == pytest.approx(19 * pixel_width, rel=1e-5)

    raster.to_stl(path, width_mm=150, zscale=2, solid=False)
    _, corners = _read_stl(path)
    assert np.ptp(corners.reshape(-1, 3)[:, 0]) == pytest.approx(150, rel=1e-5)
    assert len(corners) == 2 * 9 * 19


@pytest.mark.parametrize("width_mm", [0, -10, "100", True])
def test_to_stl_invalid_width(make_raster: MakeRaster, tmp_path: Path, width_mm: object) -> None:
    """width_mm must be a positive number."""
    with pytest.raises(ValueError, match="width_mm"):
        make_raster().to_stl(tmp_path / "model.stl", width_mm=width_mm)  # ty: ignore[invalid-argument-type]


# ------------------------------------------------------------------ glTF


def test_write_glb(tmp_path: Path) -> None:
    """The GLB holds positions (y up), normals, colors and indices."""
    vertices, triangles = build_mesh(np.arange(9.0).reshape(3, 3), z_factor=1)
    colors = np.random.default_rng(2).random((9, 3))
    path = tmp_path / "model.glb"
    write_glb(vertices, triangles, path, colors=colors)
    document, binary = _read_glb(path)

    primitive = document["meshes"][0]["primitives"][0]
    assert set(primitive["attributes"]) == {"POSITION", "NORMAL", "COLOR_0"}
    accessors, views = document["accessors"], document["bufferViews"]

    def read(index: int, dtype: str, width: int) -> np.ndarray:
        view = views[accessors[index]["bufferView"]]
        data = binary[view["byteOffset"] : view["byteOffset"] + view["byteLength"]]
        return np.frombuffer(data, dtype=dtype).reshape(accessors[index]["count"], width)

    positions = read(primitive["attributes"]["POSITION"], "<f4", 3)
    np.testing.assert_allclose(positions, np.column_stack([vertices[:, 0], vertices[:, 2], -vertices[:, 1]]))
    assert accessors[primitive["attributes"]["POSITION"]]["max"] == pytest.approx(positions.max(axis=0).tolist())
    np.testing.assert_allclose(read(primitive["attributes"]["COLOR_0"], "<f4", 3), colors, rtol=1e-6)
    np.testing.assert_array_equal(read(primitive["indices"], "<u4", 1).ravel(), triangles.ravel())
    normals = read(primitive["attributes"]["NORMAL"], "<f4", 3)
    assert (normals[:, 1] > 0).all()  # the surface faces up (+y)


def test_raster_to_glb(make_raster: MakeRaster, tmp_path: Path) -> None:
    """Raster.to_glb colors the vertices with the colormap, and leaves the model white without one."""
    raster = make_raster(height=6, width=8)
    path = tmp_path / "model.glb"
    raster.to_glb(path, solid=True)
    document, _ = _read_glb(path)
    assert "COLOR_0" in document["meshes"][0]["primitives"][0]["attributes"]

    raster.to_glb(path, cmap=None)
    document, _ = _read_glb(path)
    assert "COLOR_0" not in document["meshes"][0]["primitives"][0]["attributes"]
    minimum, maximum = document["accessors"][0]["min"], document["accessors"][0]["max"]
    assert minimum[1] == pytest.approx(0)  # standing on the ground
    assert minimum[0] == pytest.approx(-maximum[0])  # centered


# ------------------------------------------------------------------ Cloud Optimized GeoTIFF


@pytest.mark.parametrize("compress", [None, "deflate"])
def test_to_tif_cog(make_raster: MakeRaster, tmp_path: Path, compress: str | None) -> None:
    """cog=True writes a Cloud Optimized GeoTIFF with the same data, compressed with LZW by default."""
    raster = make_raster(height=600, width=700)
    path = tmp_path / "cog.tif"
    raster.to_tif(path, compress=compress, cog=True)
    with rasterio.open(path) as src:
        assert src.tags(ns="IMAGE_STRUCTURE")["LAYOUT"] == "COG"
        assert src.compression.name.lower() == (compress or "lzw")
        assert src.overviews(1)  # large enough for overviews
        assert src.tags()["imagery_sources"] == "gmted"
        np.testing.assert_array_equal(src.read(1), raster.to_numpy())
        assert src.crs == raster.crs


# ------------------------------------------------------------------ xarray


def test_to_xarray(make_raster: MakeRaster) -> None:
    """The DataArray has pixel-center coordinates, NaN for nodata and the CRS in spatial_ref."""
    pytest.importorskip("xarray")
    data = np.arange(12, dtype=np.float32).reshape(3, 4)
    data[0, 0] = -9999
    raster = Raster(data, make_raster().meta, imagery_sources="srtm")
    array = raster.to_xarray()
    assert array.dims == ("y", "x")
    assert array.x.values.tolist() == [700_500, 701_500, 702_500, 703_500]
    assert array.y.values.tolist() == [5_649_500, 5_648_500, 5_647_500]
    assert np.isnan(array.values[0, 0])
    assert array.values[2, 3] == 11
    assert "EPSG" in array.spatial_ref.attrs["crs_wkt"]
    assert array.attrs["grid_mapping"] == "spatial_ref"
    assert array.attrs["imagery_sources"] == "srtm"
    assert float(array.sel(x=701_500, y=5_648_500)) == 5


def test_to_xarray_without_xarray(make_raster: MakeRaster, monkeypatch: pytest.MonkeyPatch) -> None:
    """A clear message tells how to install xarray."""
    monkeypatch.setitem(__import__("sys").modules, "xarray", None)
    with pytest.raises(ImportError, match=r"elevatr\[xarray\]"):
        make_raster().to_xarray()


def test_models_keep_ground_proportions_in_degrees(tmp_path: Path) -> None:
    """In EPSG:4326, pixels are narrower than tall on the ground: STL and OBJ models are not stretched."""
    width, height = 30, 24
    transform = rasterio.transform.from_origin(6.75, 45.95, 0.25 / width, 0.2 / height)
    raster = Raster(np.full((height, width), 1000, np.float32), {"crs": "EPSG:4326", "transform": transform})
    dx, dy = raster._pixel_ground_size()
    assert dx / dy == pytest.approx(math.cos(math.radians(45.85)), rel=0.01)
    expected = (width - 1) * dx / ((height - 1) * dy)

    raster.to_stl(tmp_path / "model.stl", solid=False)
    _, corners = _read_stl(tmp_path / "model.stl")
    points = corners.reshape(-1, 3)
    assert np.ptp(points[:, 0]) / np.ptp(points[:, 1]) == pytest.approx(expected, rel=1e-4)

    raster.to_obj(tmp_path / "model.obj")
    lines = (tmp_path / "model.obj").read_text().splitlines()
    vertices = np.array([[float(value) for value in line.split()[1:]] for line in lines if line.startswith("v ")])
    assert np.ptp(vertices[:, 0]) / np.ptp(vertices[:, 1]) == pytest.approx(expected, rel=1e-6)
    assert vertices[:, 2].max() == pytest.approx(1000 / dx, rel=1e-5)  # elevations in units of pixel width
