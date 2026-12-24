# Copyright (c) 2025 Titouan Le Gourrierec
"""Shared fixtures: synthetic tiles and rasters, and a guard against unexpected network access."""

import re
from collections.abc import Callable
from pathlib import Path

import matplotlib as mpl
import numpy as np
import pytest
from _helpers import write_copernicus_tile, write_tile
from rasterio.transform import from_origin
from requests.adapters import HTTPAdapter

from elevatr import Raster, settings


mpl.use("Agg")  # Non-interactive backend: plt.show() does nothing.


@pytest.fixture(autouse=True)
def _block_network(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any test that reaches the network without the ``network`` marker."""
    if "network" in request.keywords:
        return

    def _send(*_args: object, **_kwargs: object) -> None:
        msg = "This test tried to access the network: mark it with @pytest.mark.network."
        raise RuntimeError(msg)

    monkeypatch.setattr(HTTPAdapter, "send", _send)


@pytest.fixture(autouse=True)
def _isolated_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Give each test its own cache folder and default settings."""
    monkeypatch.setattr(settings, "cache_folder", str(tmp_path / "elevatr-cache"))
    monkeypatch.setattr(settings, "ask_confirmation", True)
    monkeypatch.setattr(settings, "min_size_for_confirmation", 1.0)


@pytest.fixture
def fake_download(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace the tile download by the creation of a synthetic tile. Yields the downloaded URLs."""
    urls: list[str] = []

    def _download_tile(_session: object, url: str, destination: Path, *, timeout: float) -> Path:  # noqa: ARG001
        match = re.search(r"/(\d+)/(\d+)/(\d+)\.tif$", url)
        assert match is not None
        zoom, x, y = (int(group) for group in match.groups())
        urls.append(url)
        return write_tile(destination, zoom, x, y)

    monkeypatch.setattr("elevatr._download.download_tile", _download_tile)
    return urls


@pytest.fixture
def fake_copernicus(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[..., Path]:
    """
    Serve synthetic Copernicus DEM tiles from a local folder. Returns a function that writes a tile.

    Tiles that are not written do not exist, like tiles over the sea.
    """
    folder = tmp_path / "copernicus"
    folder.mkdir()
    monkeypatch.setattr("elevatr._copernicus.tile_url", lambda _source, lon, lat: str(folder / f"cop_{lon}_{lat}.tif"))
    monkeypatch.setattr("elevatr._copernicus.tile_exists", lambda _session, url, **_: Path(url).exists())

    def _write(lon: int, lat: int, **kwargs: int) -> Path:
        return write_copernicus_tile(folder, lon, lat, **kwargs)

    return _write


@pytest.fixture
def make_raster() -> Callable[..., Raster]:
    """Build a small Web Mercator raster around latitude 45°."""

    def _make(
        height: int = 20,
        width: int = 30,
        *,
        dtype: str = "float32",
        nodata: float | None = -9999,
        resolution: float = 1000.0,
    ) -> Raster:
        data = np.linspace(-50, 950, height * width).reshape(height, width).astype(dtype)
        meta = {
            "crs": "EPSG:3857",
            "transform": from_origin(700_000, 5_650_000, resolution, resolution),
            "nodata": nodata,
        }
        return Raster(data, meta, imagery_sources="gmted")

    return _make
