# Copyright (c) 2025 Titouan Le Gourrierec
"""Tests of get_elev_raster, with synthetic tiles instead of downloads."""

from pathlib import Path
from typing import Any

import pytest
from _helpers import TILE_PIXELS, tile_bounds, write_tile

import elevatr as elv
from elevatr import DownloadCancelledError, DownloadError, Raster
from elevatr._tiles import bbox_to_mercator


BBOX = (-124.5, 37.5, -122.0, 38.0)  # California coast: 1 tile at zoom 3, 2 tiles at zoom 6
ZOOM = 6


def test_returns_a_raster_covering_the_bbox(tmp_path: Path, fake_download: list[str]) -> None:
    """The raster covers the bounding box, rounded outwards to whole pixels."""
    raster = elv.get_elev_raster(BBOX, ZOOM, cache_folder=tmp_path, verbose=False)

    assert isinstance(raster, Raster)
    assert len(fake_download) == 2
    assert raster.crs == "EPSG:3857"
    assert raster.imagery_sources == "gmted"
    assert raster.bounds is not None

    pixel = raster.resolution["x"]
    requested = bbox_to_mercator(BBOX)
    for got, wanted, sign in zip(raster.bounds, requested, (-1, -1, 1, 1), strict=True):
        assert 0 <= sign * (got - wanted) < pixel  # outwards, by less than a pixel


def test_clip_tile_keeps_whole_tiles(tmp_path: Path, fake_download: list[str]) -> None:  # noqa: ARG001
    """With clip='tile', the raster is the union of the tiles."""
    raster = elv.get_elev_raster(BBOX, 3, clip="tile", cache_folder=tmp_path, verbose=False)
    assert raster.bounds == pytest.approx(tile_bounds(3, 1, 3))
    assert raster.data.shape == (TILE_PIXELS, TILE_PIXELS)


def test_reprojects_to_the_requested_crs(tmp_path: Path, fake_download: list[str]) -> None:  # noqa: ARG001
    """The raster is returned in the requested CRS, covering the bounding box."""
    raster = elv.get_elev_raster(BBOX, ZOOM, crs="EPSG:4326", cache_folder=tmp_path, verbose=False)
    assert raster.crs == "EPSG:4326"
    assert raster.bounds is not None
    min_lon, min_lat, max_lon, max_lat = raster.bounds
    assert min_lon <= BBOX[0] < BBOX[2] <= max_lon
    assert min_lat <= BBOX[1] < BBOX[3] <= max_lat


def test_delete_cache_only_removes_the_downloaded_tiles(tmp_path: Path, fake_download: list[str]) -> None:
    """The user's files and the tiles cached before the call are kept."""
    write_tile(tmp_path / "geotiff_6_10_24.tif", 6, 10, 24)  # one of the two tiles, already cached
    (tmp_path / "my_notes.txt").write_text("keep me")

    elv.get_elev_raster(BBOX, ZOOM, cache_folder=tmp_path, delete_cache=True, verbose=False)

    assert len(fake_download) == 1  # the cached tile was reused
    assert sorted(path.name for path in tmp_path.iterdir()) == ["geotiff_6_10_24.tif", "my_notes.txt"]


def test_delete_cache_removes_the_folder_it_created(tmp_path: Path, fake_download: list[str]) -> None:  # noqa: ARG001
    """A cache folder created by the call, and left empty, is removed."""
    folder = tmp_path / "new-cache"
    elv.get_elev_raster(BBOX, ZOOM, cache_folder=folder, verbose=False)
    assert not folder.exists()


def test_keep_cache_and_reuse_it(tmp_path: Path, fake_download: list[str]) -> None:
    """With delete_cache=False the tiles are kept, and the next call does not download them again."""
    elv.get_elev_raster(BBOX, ZOOM, cache_folder=tmp_path, delete_cache=False, verbose=False)
    assert len(fake_download) == 2
    assert len(list(tmp_path.glob("geotiff_*.tif"))) == 2

    elv.get_elev_raster(BBOX, ZOOM, cache_folder=tmp_path, delete_cache=False, verbose=False)
    assert len(fake_download) == 2

    elv.get_elev_raster(BBOX, ZOOM, cache_folder=tmp_path, use_cache=False, delete_cache=False, verbose=False)
    assert len(fake_download) == 4


def test_uses_the_cache_folder_from_settings(fake_download: list[str]) -> None:  # noqa: ARG001
    """Without cache_folder, settings.cache_folder is used."""
    elv.get_elev_raster(BBOX, ZOOM, delete_cache=False, verbose=False)
    assert len(list(Path(elv.settings.cache_folder).glob("geotiff_*.tif"))) == 2


def test_download_error_cleans_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """When a download fails, the tiles downloaded by the call are removed."""
    calls = []

    def _download_tile(_session: object, url: str, destination: Path, *, timeout: float) -> Path:  # noqa: ARG001
        calls.append(url)
        if len(calls) > 1:
            msg = "boom"
            raise DownloadError(msg)
        return write_tile(destination, 6, 10, 24)

    monkeypatch.setattr("elevatr._download.download_tile", _download_tile)
    monkeypatch.setattr(elv.settings, "max_workers", 1)
    folder = tmp_path / "cache"
    with pytest.raises(DownloadError, match="boom"):
        elv.get_elev_raster(BBOX, ZOOM, cache_folder=folder, verbose=False)
    assert not folder.exists()


def test_existing_empty_cache_folder_is_kept(tmp_path: Path, fake_download: list[str]) -> None:  # noqa: ARG001
    """A cache folder that existed before the call is never removed, even if empty."""
    elv.get_elev_raster(BBOX, ZOOM, cache_folder=tmp_path, verbose=False)
    assert tmp_path.is_dir()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("kwargs", "error", "match"),
    [
        ({"locations": "invalid"}, TypeError, "locations"),
        ({"zoom": 20}, ValueError, "zoom"),
        ({"crs": "invalid_crs"}, ValueError, "Invalid CRS"),
        ({"clip": "circle"}, ValueError, "clip"),
        ({"resampling": "magic"}, ValueError, "resampling"),
        ({"cache_folder": 3}, TypeError, "cache_folder"),
        ({"use_cache": "yes"}, TypeError, "use_cache"),
        ({"delete_cache": 1}, TypeError, "delete_cache"),
        ({"verbose": None}, TypeError, "verbose"),
    ],
)
def test_invalid_arguments_fail_before_downloading(
    fake_download: list[str], kwargs: dict, error: type[Exception], match: str
) -> None:
    """Every argument is checked before anything is downloaded."""
    arguments: dict[str, Any] = {"locations": BBOX, "zoom": ZOOM, **kwargs}
    with pytest.raises(error, match=match):
        elv.get_elev_raster(**arguments)
    assert fake_download == []


class TestConfirmation:
    """Confirmation before large downloads."""

    @pytest.fixture(autouse=True)
    def _small_limit(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(elv.settings, "min_size_for_confirmation", 0.0)

    def test_non_interactive_session_raises(self, monkeypatch: pytest.MonkeyPatch, fake_download: list[str]) -> None:
        """Without a terminal, the download is cancelled with an explanation instead of blocking."""
        monkeypatch.setattr("elevatr._core._is_interactive", lambda: False)
        with pytest.raises(DownloadCancelledError, match="ask_confirmation = False"):
            elv.get_elev_raster(BBOX, ZOOM, verbose=False)
        assert fake_download == []

    @pytest.mark.parametrize("answer", ["n", "", "no"])
    def test_user_declines(self, monkeypatch: pytest.MonkeyPatch, fake_download: list[str], answer: str) -> None:
        """Anything but yes cancels the download."""
        monkeypatch.setattr("elevatr._core._is_interactive", lambda: True)
        monkeypatch.setattr("builtins.input", lambda _prompt: answer)
        with pytest.raises(DownloadCancelledError, match="cancelled by the user"):
            elv.get_elev_raster(BBOX, ZOOM, verbose=False)
        assert fake_download == []

    @pytest.mark.parametrize("answer", ["y", "Y", " yes "])
    def test_user_accepts(self, monkeypatch: pytest.MonkeyPatch, fake_download: list[str], answer: str) -> None:
        """Answering yes downloads the tiles."""
        monkeypatch.setattr("elevatr._core._is_interactive", lambda: True)
        monkeypatch.setattr("builtins.input", lambda _prompt: answer)
        elv.get_elev_raster(BBOX, ZOOM, verbose=False)
        assert len(fake_download) == 2

    def test_confirmation_disabled(self, monkeypatch: pytest.MonkeyPatch, fake_download: list[str]) -> None:
        """With ask_confirmation = False, nothing is asked."""
        monkeypatch.setattr(elv.settings, "ask_confirmation", False)
        monkeypatch.setattr("elevatr._core._is_interactive", lambda: False)
        elv.get_elev_raster(BBOX, ZOOM, verbose=False)
        assert len(fake_download) == 2
