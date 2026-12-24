# Copyright (c) 2025 Titouan Le Gourrierec
"""Tests of slope, aspect and hillshade, on planes of known slope."""

import math

import matplotlib.pyplot as plt
import numpy as np
import pytest
from pyproj import Geod, Transformer
from rasterio.transform import from_origin

from elevatr import Raster
from elevatr._terrain import pixel_sizes


GEOD = Geod(ellps="WGS84")
RISE = 10.0  # meters per pixel


def _plane(crs: str, direction: str = "east", latitude: float = 60.0) -> tuple[Raster, float]:
    """
    Return a 20 x 20 raster rising by RISE per pixel towards the east or the north, and the size of its pixels.

    The pixels are 0.001° (geographic) or 100 m (Web Mercator), around ``latitude``.
    """
    if crs == "EPSG:4326":
        transform, step = from_origin(10.0, latitude + 0.01, 0.001, 0.001), 0.001
        lon, lat = 10.01, latitude
        size = (
            GEOD.inv(lon, lat, lon + step, lat)[2] if direction == "east" else GEOD.inv(lon, lat, lon, lat + step)[2]
        )
    else:
        x, y = Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform(10.0, latitude + 0.01)
        transform = from_origin(x, y, 100, 100)
        # About 100 * cos(latitude), corrected for the ellipsoid.
        to_lonlat = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
        (lon0, lat0), (lon1, lat1) = (to_lonlat.transform(x + dx, y - 1000) for dx in (1000, 1100))
        size = GEOD.inv(lon0, lat0, lon1, lat1)[2]
    ramp = np.arange(20, dtype=np.float32) * RISE
    data = np.tile(ramp, (20, 1)) if direction == "east" else np.tile(ramp[::-1, np.newaxis], (1, 20))
    return Raster(data, {"crs": crs, "transform": transform, "nodata": -9999}), size


@pytest.mark.parametrize("crs", ["EPSG:4326", "EPSG:3857"])
def test_pixel_sizes_are_measured_on_the_ground(crs: str) -> None:
    """At 60°, a 0.001° or 100 m Web Mercator pixel is about half as wide on the ground as at the equator."""
    raster, size = _plane(crs)
    assert raster.transform is not None
    dx, dy = pixel_sizes(raster.transform, raster.crs, raster.height, raster.width)
    assert dx.shape == (20, 1)
    assert dx[10, 0] == pytest.approx(size, rel=1e-3)
    if crs == "EPSG:3857":  # square pixels, give or take the flattening of the ellipsoid
        assert dy[10, 0] == pytest.approx(size, rel=0.01)


def test_pixel_sizes_without_crs() -> None:
    """Without CRS, the units are meters."""
    dx, dy = pixel_sizes(from_origin(0, 0, 30, 20), None, 3, 4)
    assert (dx[0, 0], dy[0, 0]) == (30, 20)


@pytest.mark.parametrize("crs", ["EPSG:4326", "EPSG:3857"])
def test_slope_of_a_plane_at_60_degrees(crs: str) -> None:
    """The slope uses distances on the ground, not CRS units."""
    raster, size = _plane(crs)
    slope = raster.slope()
    assert slope.dtype == "float32"
    assert slope.nodata is not None
    assert np.isnan(slope.nodata)
    assert slope.crs == raster.crs
    expected = math.degrees(math.atan(RISE / size))
    np.testing.assert_allclose(slope.data[5:15, 5:15], expected, rtol=2e-3)
    percent = raster.slope(units="percent")
    np.testing.assert_allclose(percent.data[10, 10], 100 * RISE / size, rtol=2e-3)


@pytest.mark.parametrize(("direction", "facing"), [("east", 270), ("north", 180)])
def test_aspect_faces_downhill(direction: str, facing: float) -> None:
    """A plane rising to the east faces west (270°); rising to the north, it faces south (180°)."""
    raster, _ = _plane("EPSG:3857", direction)
    np.testing.assert_allclose(raster.aspect().data[5:15, 5:15], facing, atol=1e-3)


def test_flat_terrain() -> None:
    """Flat pixels have no aspect, and a hillshade of 255 * sin(altitude)."""
    raster = Raster(np.zeros((5, 5)), {"crs": "EPSG:3857", "transform": from_origin(0, 0, 10, 10)})
    assert np.isnan(raster.aspect().data).all()
    assert raster.slope().data.max() == 0
    np.testing.assert_allclose(raster.hillshade(altitude=30).data, 255 * 0.5, rtol=1e-5)


def test_hillshade_lights_slopes_facing_the_light() -> None:
    """A slope facing west is lit by a light from the west and in shadow with a light from the east."""
    raster, _ = _plane("EPSG:3857")  # faces west
    west, east = raster.hillshade(azimuth=270).data[10, 10], raster.hillshade(azimuth=90).data[10, 10]
    assert west > east
    flat = 255 * math.sin(math.radians(45))
    assert east < flat < west
    exaggerated = raster.hillshade(azimuth=90, z_factor=10).data[10, 10]
    assert exaggerated < east


def test_missing_values_propagate() -> None:
    """Pixels next to nodata are NaN."""
    raster, _ = _plane("EPSG:3857")
    raster.data[10, 10] = -9999
    slope = raster.slope().data
    assert np.isnan(slope[10, 10])
    assert np.isnan(slope[10, 11])
    assert not np.isnan(slope[5, 5])


@pytest.mark.parametrize(
    ("kwargs", "error", "match"),
    [({"altitude": 120}, ValueError, "between 0 and 90"), ({"azimuth": "north"}, TypeError, "azimuth must be")],
)
def test_hillshade_invalid_arguments(kwargs: dict[str, object], error: type[Exception], match: str) -> None:
    """The light must be a valid direction."""
    raster, _ = _plane("EPSG:3857")
    with pytest.raises(error, match=match):
        raster.hillshade(**kwargs)  # ty: ignore[invalid-argument-type]


def test_errors() -> None:
    """Invalid units, too small or not georeferenced rasters are rejected."""
    raster, _ = _plane("EPSG:3857")
    with pytest.raises(ValueError, match="units"):
        raster.slope(units="radians")
    with pytest.raises(ValueError, match="at least 2 rows"):
        Raster(np.zeros((1, 5)), {"crs": "EPSG:3857", "transform": from_origin(0, 0, 1, 1)}).slope()
    with pytest.raises(ValueError, match="no transform"):
        Raster(np.zeros((5, 5)), {}).slope()


def test_show_with_hillshade() -> None:
    """The shaded relief is drawn over the colors."""
    raster, _ = _plane("EPSG:3857")
    _, ax = plt.subplots()
    raster.show(hillshade=True, ax=ax)
    assert len(ax.images) == 2
    plt.close("all")
