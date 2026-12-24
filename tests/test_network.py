# Copyright (c) 2025 Titouan Le Gourrierec
"""End-to-end tests against the real services. Skip them with ``pytest -m "not network"``."""

from pathlib import Path

import numpy as np
import pytest
import rasterio

import elevatr as elv
from elevatr._render3d import download_basemap


pytestmark = pytest.mark.network


def test_get_elev_raster_downloads_real_tiles(tmp_path: Path) -> None:
    """A small area around Mont Blanc has realistic elevations and known sources."""
    raster = elv.get_elev_raster((6.8, 45.8, 6.9, 45.9), zoom=9, cache_folder=tmp_path, verbose=False)

    assert raster.dtype == "int16"
    assert 4000 < raster.data.max() < 4900
    assert raster.imagery_sources
    assert not raster.to_numpy(masked=True).mask.any()
    assert list(tmp_path.iterdir()) == []  # delete_cache=True


def test_cached_tiles_keep_their_sources(tmp_path: Path) -> None:
    """Tiles are tagged with their imagery sources, so a cached tile still knows where it comes from."""
    elv.get_elev_raster((1, 1, 2, 2), zoom=2, cache_folder=tmp_path, delete_cache=False, verbose=False)
    (tile,) = tmp_path.glob("geotiff_*.tif")
    with rasterio.open(tile) as dataset:
        assert dataset.tags()["imagery_sources"]
        assert np.issubdtype(dataset.dtypes[0], np.integer)


def test_download_basemap(tmp_path: Path) -> None:
    """A satellite image is downloaded for a Web Mercator extent."""
    pytest.importorskip("contextily")
    path = tmp_path / "basemap.png"
    download_basemap((745_000, 5_740_000, 780_000, 5_772_000), path, zoom=8)
    assert path.stat().st_size > 0
