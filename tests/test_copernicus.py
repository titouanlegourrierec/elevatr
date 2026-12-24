# Copyright (c) 2025 Titouan Le Gourrierec
"""Tests of the Copernicus DEM source, with synthetic local tiles instead of remote reads."""

import doctest
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import requests

import elevatr as elv
from elevatr import DownloadCancelledError, DownloadError, _copernicus
from elevatr._copernicus import estimate_size_gb, existing_tiles, remote_reading, tile_exists, tile_url


WriteTile = Callable[..., Path]
BBOX = (6.25, 45.25, 6.75, 45.75)


def test_docstring_examples() -> None:
    """The examples of the module are correct."""
    assert doctest.testmod(_copernicus).failed == 0


def test_tile_url() -> None:
    """URLs point to the public buckets of the AWS Open Data registry."""
    assert tile_url("copernicus", 6, 45) == (
        "https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N45_00_E006_00_DEM/"
        "Copernicus_DSM_COG_10_N45_00_E006_00_DEM.tif"
    )
    assert tile_url("copernicus-90", -75, -13).startswith("https://copernicus-dem-90m.s3.amazonaws.com/")


def test_estimate_size_gb() -> None:
    """GLO-30 has 9 times more pixels than GLO-90; tiles north of 50° have fewer columns."""
    glo30, glo90 = estimate_size_gb((6, 45, 7, 46), "copernicus"), estimate_size_gb((6, 45, 7, 46), "copernicus-90")
    assert glo30 == pytest.approx(9 * glo90)
    assert 0.02 < glo30 < 0.06
    assert estimate_size_gb((6, 65, 7, 66), "copernicus") == pytest.approx(glo30 / 2)
    assert estimate_size_gb((179, 0, -179, 1), "copernicus") == pytest.approx(
        2 * estimate_size_gb((6, 0, 7, 1), "copernicus")
    )


def test_reads_one_tile(fake_copernicus: WriteTile) -> None:
    """The raster is in WGS84, cropped to the box rounded outwards, with the values of the tile."""
    fake_copernicus(6, 45)
    raster = elv.get_elev_raster(BBOX, source="copernicus", verbose=False)

    assert raster.crs == "EPSG:4326"
    assert raster.dtype == "float32"
    assert raster.imagery_sources == "Copernicus DEM GLO-30"
    assert raster.bounds is not None
    pixel = 1 / 12
    for got, wanted, sign in zip(raster.bounds, BBOX, (-1, -1, 1, 1), strict=True):
        assert 0 <= sign * (got - wanted) < pixel
    # Rows of the tile are 45006 + row / 12: the top row of the raster is row 3 of the tile.
    assert raster.data[0, 0] == pytest.approx(45060 + 3 / 12)
    assert not np.isnan(raster.data).any()


def test_tiles_are_placed_side_by_side(fake_copernicus: WriteTile) -> None:
    """Four tiles make a continuous raster."""
    for lon in (6, 7):
        for lat in (45, 46):
            fake_copernicus(lon, lat)
    raster = elv.get_elev_raster((6.5, 45.5, 7.5, 46.5), source="copernicus-90", verbose=False)
    assert raster.data.shape == (13, 13)
    assert not np.isnan(raster.data).any()
    assert raster.data[0, 0] == pytest.approx(46060 + 6 / 12)  # top-left: tile (6, 46)
    assert raster.data[-1, -1] == pytest.approx(45070 + 6 / 12)  # bottom-right: tile (7, 45)


def test_tiles_with_fewer_columns_are_resampled(fake_copernicus: WriteTile) -> None:
    """North of 50°, tiles have fewer columns: they are resampled to the finest grid, without gap."""
    fake_copernicus(25, 49)
    fake_copernicus(25, 50, width_divisor=2)
    raster = elv.get_elev_raster((25.2, 49.6, 25.8, 50.4), source="copernicus", verbose=False)
    assert raster.resolution["x"] == pytest.approx(1 / 12)
    assert not np.isnan(raster.data).any()
    top = raster.data[0]
    assert np.all(top[0::2] == top[0])  # pairs of columns come from the same pixel


def test_missing_tiles_are_nan(fake_copernicus: WriteTile) -> None:
    """There is no tile over the sea: those pixels are NaN."""
    fake_copernicus(6, 45)
    raster = elv.get_elev_raster((6.5, 45.5, 7.5, 45.9), source="copernicus", verbose=False)
    masked = raster.to_numpy(masked=True)
    assert not np.ma.getmaskarray(masked)[:, 0].any()
    assert np.ma.getmaskarray(masked)[:, -1].all()


@pytest.mark.usefixtures("fake_copernicus")
def test_no_tile_at_all() -> None:
    """An area without any tile is an error."""
    with pytest.raises(DownloadError, match="no tiles over the sea"):
        elv.get_elev_raster(BBOX, source="copernicus", verbose=False)


def test_clip_tile_keeps_whole_tiles(fake_copernicus: WriteTile) -> None:
    """clip='tile' returns the whole tiles."""
    fake_copernicus(6, 45)
    raster = elv.get_elev_raster(BBOX, source="copernicus", clip="tile", verbose=False)
    assert raster.data.shape == (12, 12)
    assert raster.bounds == pytest.approx((6 - 1 / 24, 45 + 1 / 24, 7 - 1 / 24, 46 + 1 / 24))


def test_crosses_the_antimeridian(fake_copernicus: WriteTile) -> None:
    """Tiles west of 180° are moved east, so that longitudes go beyond 180°."""
    fake_copernicus(179, -17)
    fake_copernicus(-180, -17)
    raster = elv.get_elev_raster((179.5, -16.9, -179.5, -16.1), source="copernicus", verbose=False)
    assert raster.bounds is not None
    assert raster.bounds[0] < 180 < raster.bounds[2]
    assert not np.isnan(raster.data).any()
    assert raster.data[0, 0] == pytest.approx(-17000 + 1790 + 1 / 12)  # tile (179, -17)
    assert raster.data[0, -1] == pytest.approx(-17000 - 1800 + 1 / 12)  # tile (-180, -17)


def test_reprojects_to_the_requested_crs(fake_copernicus: WriteTile) -> None:
    """Crs reprojects the raster; the default keeps the CRS of the source."""
    fake_copernicus(6, 45)
    raster = elv.get_elev_raster(BBOX, source="copernicus", crs="EPSG:3857", verbose=False)
    assert raster.crs == "EPSG:3857"


@pytest.mark.parametrize(("kwargs", "match"), [({"zoom": 10}, "only apply"), ({"resolution": 30}, "only apply")])
def test_zoom_and_resolution_are_rejected(kwargs: dict[str, Any], match: str) -> None:
    """The Copernicus DEM has a fixed resolution."""
    with pytest.raises(ValueError, match=match):
        elv.get_elev_raster(BBOX, source="copernicus", verbose=False, **kwargs)


def test_invalid_source() -> None:
    """Unknown sources are rejected."""
    with pytest.raises(ValueError, match="source must be one of"):
        elv.get_elev_raster(BBOX, 5, source="srtm", verbose=False)


def test_confirmation_uses_the_copernicus_estimate(monkeypatch: pytest.MonkeyPatch) -> None:
    """Large reads ask for confirmation, like downloads."""
    monkeypatch.setattr(elv.settings, "min_size_for_confirmation", 0.01)
    monkeypatch.setattr("elevatr._core._is_interactive", lambda: False)
    with pytest.raises(DownloadCancelledError):
        elv.get_elev_raster((6, 45, 7, 46), source="copernicus", verbose=False)


class FakeHeadSession:
    """A session whose HEAD requests return a status code, or raise."""

    def __init__(self, status: int = 200, error: Exception | None = None) -> None:
        self.status, self.error = status, error

    def head(self, _url: str, **_: object) -> requests.Response:
        if self.error is not None:
            raise self.error
        response = requests.Response()
        response.status_code = self.status
        return response


@pytest.mark.parametrize(("status", "expected"), [(200, True), (404, False), (403, False)])
def test_tile_exists(status: int, expected: bool) -> None:  # noqa: FBT001
    """Missing tiles answer 404 (or 403)."""
    assert tile_exists(FakeHeadSession(status), "url", timeout=1) is expected  # ty: ignore[invalid-argument-type]


@pytest.mark.parametrize("session", [FakeHeadSession(500), FakeHeadSession(error=requests.ConnectionError("down"))])
def test_tile_exists_errors(session: FakeHeadSession) -> None:
    """Server and connection errors are not mistaken for missing tiles."""
    with pytest.raises(DownloadError, match="Failed to reach"):
        tile_exists(session, "url", timeout=1)  # ty: ignore[invalid-argument-type]


def test_existing_tiles_checks_each_url_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Duplicates are checked once, in parallel."""
    checked: list[str] = []

    def _exists(_session: object, url: str, **_: object) -> bool:
        checked.append(url)
        return url != "sea"

    monkeypatch.setattr("elevatr._copernicus.tile_exists", _exists)
    assert existing_tiles(["a", "sea", "a", "b"]) == {"a", "b"}
    assert sorted(checked) == ["a", "b", "sea"]


def test_remote_reading_errors_are_download_errors(tmp_path: Path) -> None:
    """GDAL errors while reading become DownloadError."""
    with pytest.raises(DownloadError, match="Failed to read the Copernicus DEM"), remote_reading():
        _copernicus._tile_grid(str(tmp_path / "missing.tif"))


@pytest.mark.network
def test_real_copernicus_tile() -> None:
    """Mont Blanc in the real GLO-90."""
    raster = elv.get_elev_raster((6.85, 45.82, 6.88, 45.84), source="copernicus-90", verbose=False)
    assert 4700 < np.nanmax(raster.data) < 4850
