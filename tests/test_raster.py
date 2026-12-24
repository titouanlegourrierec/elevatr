# Copyright (c) 2025 Titouan Le Gourrierec
"""Tests of the Raster class."""

import math
from collections.abc import Callable
from pathlib import Path
from unittest.mock import patch

import matplotlib.pyplot as plt
import numpy as np
import pytest
import rasterio
from matplotlib.axes import Axes
from rasterio.transform import from_origin
from rasterio.warp import transform_bounds

from elevatr import Raster


META = {"crs": "EPSG:3857", "transform": from_origin(0, 10_000, 1000, 1000), "nodata": -9999}

MakeRaster = Callable[..., Raster]


# ---------------------------------------------------------------- construction and metadata


@pytest.mark.parametrize("shape", [(4, 5), (1, 4, 5)])
def test_init_accepts_2d_and_single_band_3d(shape: tuple[int, ...]) -> None:
    """Data of shape (h, w) or (1, h, w) is stored as (h, w), and the metadata follows it."""
    raster = Raster(np.zeros(shape, dtype=np.int16), META)
    assert raster.data.shape == (4, 5)
    assert (raster.height, raster.width, raster.count, raster.dtype) == (4, 5, 1, "int16")
    assert raster.meta["height"] == 4
    assert raster.meta["width"] == 5
    assert raster.meta["dtype"] == "int16"


@pytest.mark.parametrize("shape", [(2, 4, 5), (5,), (1, 1, 2, 2)])
def test_init_rejects_other_shapes(shape: tuple[int, ...]) -> None:
    """Multi-band and non-grid data is rejected instead of being silently truncated."""
    with pytest.raises(ValueError, match="single-band"):
        Raster(np.zeros(shape), META)


def test_init_does_not_modify_the_given_meta() -> None:
    """The metadata dictionary is copied."""
    meta = {**META, "imagery_sources": "gmted", "bounds": (0, 0, 1, 1)}
    raster = Raster(np.zeros((2, 2)), meta)
    assert raster.imagery_sources == "gmted"
    assert "imagery_sources" not in raster.meta
    assert "bounds" not in raster.meta
    assert "imagery_sources" in meta


def test_setting_data_updates_the_metadata() -> None:
    """The metadata cannot drift from the data."""
    raster = Raster(np.zeros((2, 2), dtype=np.int16), META)
    raster.data = np.zeros((3, 6), dtype=np.float32)
    assert raster.meta["height"] == 3
    assert raster.meta["width"] == 6
    assert raster.meta["dtype"] == "float32"


def test_properties(make_raster: MakeRaster) -> None:
    """Georeferencing properties are derived from the metadata."""
    raster = make_raster(20, 30)
    assert raster.crs == "EPSG:3857"
    assert raster.nodata == -9999
    assert raster.driver == "GTiff"
    assert raster.bounds == (700_000.0, 5_630_000.0, 730_000.0, 5_650_000.0)
    assert raster.resolution == {"x": 1000.0, "y": 1000.0, "unit": "metre"}


def test_properties_without_georeferencing() -> None:
    """A raster without transform has no bounds and an unknown resolution."""
    raster = Raster(np.zeros((2, 2)), {})
    assert raster.bounds is None
    assert raster.resolution == {"x": None, "y": None, "unit": "unknown"}
    assert "resolution=unknown" in repr(raster)


def test_repr(make_raster: MakeRaster) -> None:
    """The representation is short and does not dump the data."""
    text = repr(make_raster(20, 30))
    assert text.startswith("Raster(shape=(20, 30), dtype=float32, crs=EPSG:3857, resolution=1000 metre")
    assert len(text) < 200


def test_copy_is_independent(make_raster: MakeRaster) -> None:
    """Changing a copy does not change the original."""
    raster = make_raster()
    copy = raster.copy()
    copy.data[0, 0] = 1234
    copy.meta["nodata"] = 0
    assert raster.data[0, 0] != 1234
    assert raster.nodata == -9999
    assert copy.imagery_sources == raster.imagery_sources


# ---------------------------------------------------------------- nodata


def test_to_numpy_masks_nodata(make_raster: MakeRaster) -> None:
    """The masked array hides the nodata pixels."""
    raster = make_raster(4, 4)
    raster.data[0, 0] = -9999
    assert raster.to_numpy() is raster.data
    masked = raster.to_numpy(masked=True)
    assert isinstance(masked, np.ma.MaskedArray)
    mask = np.ma.getmaskarray(masked)
    assert mask.sum() == 1
    assert mask[0, 0]


def test_nan_is_missing_in_float_rasters(make_raster: MakeRaster) -> None:
    """NaN pixels are missing, even without a nodata value."""
    raster = make_raster(4, 4, nodata=None)
    raster.data[1, 1] = np.nan
    assert raster.to_numpy(masked=True).mask.sum() == 1


# ---------------------------------------------------------------- GeoTIFF export


@pytest.mark.parametrize("compress", [None, "lzw", "DEFLATE", "zstd"])
def test_to_tif_round_trip(make_raster: MakeRaster, tmp_path: Path, compress: str | None) -> None:
    """The GeoTIFF holds the data, georeferencing, nodata and imagery sources."""
    raster = make_raster(8, 12)
    path = tmp_path / "out.tif"
    raster.to_tif(path, compress=compress)

    with rasterio.open(path) as dataset:
        np.testing.assert_array_equal(dataset.read(1), raster.data)
        assert dataset.crs == "EPSG:3857"
        assert dataset.transform == raster.transform
        assert dataset.nodata == -9999
        assert dataset.tags()["imagery_sources"] == "gmted"
        assert (dataset.compression.value.lower() if dataset.compression else None) == (
            compress.lower() if compress else None
        )
    assert "compress" not in raster.meta  # the raster is not modified


def test_to_tif_invalid_compression(make_raster: MakeRaster, tmp_path: Path) -> None:
    """An unknown compression raises a ValueError."""
    with pytest.raises(ValueError, match="Invalid compression type"):
        make_raster().to_tif(tmp_path / "out.tif", compress="zip")


def test_to_tif_after_reprojection(make_raster: MakeRaster, tmp_path: Path) -> None:
    """A reprojected raster is written with its new CRS."""
    raster = make_raster().reproject("EPSG:4326")
    raster.to_tif(tmp_path / "out.tif")
    with rasterio.open(tmp_path / "out.tif") as dataset:
        assert dataset.crs == "EPSG:4326"
        assert dataset.bounds == pytest.approx(raster.bounds)


# ---------------------------------------------------------------- reprojection


@pytest.mark.parametrize("dst_crs", ["EPSG:4326", "EPSG:2154", "EPSG:32631"])
def test_reproject_keeps_the_footprint(make_raster: MakeRaster, dst_crs: str) -> None:
    """The reprojected raster covers the whole footprint, with less than a pixel of margin, and no shift."""
    raster = make_raster(20, 30)
    assert raster.bounds is not None
    expected = transform_bounds("EPSG:3857", dst_crs, *raster.bounds, densify_pts=21)

    result = raster.reproject(dst_crs)

    assert result is raster
    assert raster.crs == dst_crs
    assert raster.bounds is not None
    left, bottom, right, top = raster.bounds
    assert left == pytest.approx(expected[0])
    assert top == pytest.approx(expected[3])
    assert 0 <= right - expected[2] < raster.resolution["x"]
    assert 0 <= expected[1] - bottom < raster.resolution["y"]


def test_reproject_fills_new_pixels_with_nodata(make_raster: MakeRaster) -> None:
    """Pixels outside the source raster are nodata, and the values stay in the source range."""
    raster = make_raster(40, 40, dtype="int16")
    raster.reproject("EPSG:2154")
    valid = raster.to_numpy(masked=True)
    assert valid.mask.any()  # the corners of a rotated raster
    assert valid.min() >= -50
    assert valid.max() <= 950
    assert raster.dtype == "int16"


def test_reproject_nearest_keeps_original_values(make_raster: MakeRaster) -> None:
    """With nearest resampling, every value comes from the source."""
    raster = make_raster(10, 10, dtype="int16")
    source_values = set(np.unique(raster.data))
    raster.reproject("EPSG:4326", resampling="nearest")
    assert set(np.unique(raster.to_numpy(masked=True).compressed())) <= source_values


def test_reproject_float_without_nodata_uses_nan(make_raster: MakeRaster) -> None:
    """A float raster without nodata gets NaN as nodata."""
    raster = make_raster(20, 20, nodata=None).reproject("EPSG:2154")
    assert raster.nodata is not None
    assert math.isnan(raster.nodata)


def test_reproject_to_the_same_crs_is_a_no_op(make_raster: MakeRaster) -> None:
    """Reprojecting to the current CRS does not resample the data."""
    raster = make_raster()
    data = raster.data
    assert raster.reproject("EPSG:3857").data is data


def test_reproject_errors(make_raster: MakeRaster) -> None:
    """Invalid CRS, invalid resampling and rasters without CRS raise a ValueError."""
    with pytest.raises(ValueError, match="Invalid CRS"):
        make_raster().reproject("invalid_crs")
    with pytest.raises(ValueError, match="resampling"):
        make_raster().reproject("EPSG:4326", resampling="magic")
    with pytest.raises(ValueError, match="no CRS"):
        Raster(np.zeros((2, 2)), {}).reproject("EPSG:4326")


# ---------------------------------------------------------------- clip


def _geographic_raster(dtype: str = "float32", nodata: float | None = None) -> Raster:
    """Return a 10 x 10 raster of 0.1° pixels between 0°E-1°E and 0°N-1°N, valued 1."""
    meta = {"crs": "EPSG:4326", "transform": from_origin(0, 1, 0.1, 0.1), "nodata": nodata}
    return Raster(np.ones((10, 10), dtype=dtype), meta)


SQUARE = {"type": "Polygon", "coordinates": [[(0.2, 0.2), (0.6, 0.2), (0.6, 0.6), (0.2, 0.6), (0.2, 0.2)]]}


def test_clip_crops_and_masks() -> None:
    """The raster is cropped to the polygon, whose outside pixels become nodata."""
    triangle = {"type": "Polygon", "coordinates": [[(0.2, 0.2), (0.6, 0.2), (0.2, 0.6), (0.2, 0.2)]]}
    raster = _geographic_raster()
    assert raster.clip(triangle) is raster
    assert raster.bounds == pytest.approx((0.2, 0.2, 0.6, 0.6))
    assert raster.nodata is not None
    assert np.isnan(raster.nodata)  # float raster without nodata: NaN is used
    masked = raster.to_numpy(masked=True)
    assert not np.ma.getmaskarray(masked)[-1, 0]  # bottom-left corner, inside
    assert np.ma.getmaskarray(masked)[0, -1]  # top-right corner, outside


def test_clip_without_crop_keeps_the_shape() -> None:
    """With crop=False, only the mask is applied."""
    raster = _geographic_raster("int16").clip(SQUARE, crop=False)
    assert raster.data.shape == (10, 10)
    assert raster.nodata == -9999  # integer raster without nodata: -9999 is used
    assert raster.to_numpy(masked=True).count() == 16


def test_clip_all_touched_keeps_more_pixels() -> None:
    """all_touched keeps the pixels crossed by the edges."""
    small = {"type": "Polygon", "coordinates": [[(0.25, 0.25), (0.35, 0.25), (0.35, 0.35), (0.25, 0.25)]]}
    default = _geographic_raster().clip(small, crop=False).to_numpy(masked=True).count()
    touched = _geographic_raster().clip(small, crop=False, all_touched=True).to_numpy(masked=True).count()
    assert touched > default


def test_clip_in_web_mercator(make_raster: MakeRaster) -> None:
    """The geometry, in WGS84, is projected to the CRS of the raster."""
    raster = make_raster(20, 30)
    assert raster.bounds is not None
    lon_lat = transform_bounds("EPSG:3857", "EPSG:4326", *raster.bounds)
    west, south, east, north = lon_lat
    half = {
        "type": "Polygon",
        "coordinates": [[(west, south), ((west + east) / 2, south), ((west + east) / 2, north), (west, north)]],
    }
    raster.clip(half)
    assert raster.width == pytest.approx(15, abs=1)


def test_clip_errors(make_raster: MakeRaster) -> None:
    """No polygon, no overlap or no georeferencing raise a ValueError."""
    with pytest.raises(ValueError, match="no Polygon"):
        _geographic_raster().clip({"type": "Point", "coordinates": (0.5, 0.5)})
    far = {"type": "Polygon", "coordinates": [[(50, 50), (51, 50), (51, 51), (50, 50)]]}
    with pytest.raises(ValueError, match="does not intersect"):
        _geographic_raster().clip(far)
    with pytest.raises(ValueError, match="does not cover"):
        _geographic_raster().clip(far, crop=False)
    with pytest.raises(ValueError, match="no CRS"):
        Raster(np.zeros((2, 2)), {}).clip(SQUARE)
    with pytest.raises(TypeError):
        make_raster().clip("not a geometry")


# ---------------------------------------------------------------- ground resolution


def test_ground_resolution_in_web_mercator(make_raster: MakeRaster) -> None:
    """Web Mercator meters are stretched by 1 / cos(latitude): a pixel is smaller on the ground."""
    raster = make_raster(20, 30)
    latitude = 45.2  # center of the test raster
    assert raster._ground_resolution() == pytest.approx(1000 * math.cos(math.radians(latitude)), rel=0.01)


def test_ground_resolution_in_degrees() -> None:
    """A geographic raster has a resolution in meters, not in degrees."""
    raster = Raster(np.zeros((10, 10)), {"crs": "EPSG:4326", "transform": from_origin(0, 0.05, 0.01, 0.01)})
    assert raster._ground_resolution() == pytest.approx(1110, rel=0.01)


def test_ground_resolution_without_crs() -> None:
    """Without CRS, the units are assumed to be meters."""
    raster = Raster(np.zeros((2, 2)), {"transform": from_origin(0, 0, 30, 30)})
    assert raster._ground_resolution() == 30
    with pytest.raises(ValueError, match="no transform"):
        Raster(np.zeros((2, 2)), {})._ground_resolution()


# ---------------------------------------------------------------- display


def test_show_returns_the_axes(make_raster: MakeRaster) -> None:
    """show() draws the image with its colorbar and returns the axes."""
    with patch("matplotlib.pyplot.show") as mock_show:
        ax = make_raster().show()
    mock_show.assert_called_once()
    assert len(ax.figure.axes) == 2  # image and colorbar
    plt.close("all")


def _hidden_pixels(ax: Axes) -> np.ndarray:
    image = ax.images[0].get_array()
    assert image is not None
    return np.isnan(np.ma.getdata(image))


def test_show_masks_nodata_and_negative_values(make_raster: MakeRaster) -> None:
    """Nodata pixels are always hidden, negative values only with clip_zero."""
    raster = make_raster(4, 4)
    raster.data[0, 0] = -9999
    with patch("matplotlib.pyplot.show"):
        hidden = _hidden_pixels(raster.show())
        assert hidden[0, 0]
        assert hidden.sum() == 1

        hidden = _hidden_pixels(raster.show(clip_zero=True))
        assert hidden.sum() == np.count_nonzero(raster.data < 0)
    plt.close("all")


def test_show_on_given_axes(make_raster: MakeRaster, tmp_path: Path) -> None:
    """With ax, the image is drawn on it, saved if asked, and plt.show() is left to the caller."""
    fig, ax = plt.subplots()
    with patch("matplotlib.pyplot.show") as mock_show:
        result = make_raster().show(
            ax=ax, show_extras=False, cmap=plt.get_cmap("terrain"), file_path=tmp_path / "a.png"
        )
    mock_show.assert_not_called()
    assert result is ax
    assert (tmp_path / "a.png").exists()
    assert plt.get_cmap("terrain").get_bad()[3] == 0  # the registered colormap is not modified
    plt.close(fig)


def test_quit_is_deprecated_and_safe(tmp_path: Path) -> None:
    """Raster.quit() still clears the cache, without deleting other files."""
    (tmp_path / "geotiff_1_0_0.tif").write_text("x")
    (tmp_path / "keep.txt").write_text("x")
    with pytest.deprecated_call():
        Raster.quit(cache_folder=tmp_path)
    assert [path.name for path in tmp_path.iterdir()] == ["keep.txt"]
