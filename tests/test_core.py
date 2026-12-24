# Copyright (c) 2025 Titouan Le Gourrierec
"""Tests of get_elev_raster, with synthetic tiles instead of downloads."""

from pathlib import Path
from typing import Any

import numpy as np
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


TRIANGLE = {
    "type": "Polygon",
    "coordinates": [[(-124.5, 37.5), (-122.0, 37.5), (-123.25, 38.0), (-124.5, 37.5)]],
}


class TestGeometries:
    """Geometries can replace the bounding box, and clip the raster."""

    def test_geometry_uses_its_bounding_box(self, tmp_path: Path, fake_download: list[str]) -> None:
        """A polygon downloads the tiles of its bounding box; clip='bbox' does not mask anything."""
        raster = elv.get_elev_raster(TRIANGLE, ZOOM, cache_folder=tmp_path, verbose=False)
        expected = elv.get_elev_raster(BBOX, ZOOM, cache_folder=tmp_path, verbose=False)
        assert len(fake_download) == 4
        assert raster.bounds == expected.bounds
        np.testing.assert_array_equal(raster.data, expected.data)

    def test_clip_geometry_masks_outside_pixels(self, tmp_path: Path, fake_download: list[str]) -> None:  # noqa: ARG002
        """With clip='geometry', the pixels outside the polygon are nodata."""
        raster = elv.get_elev_raster(TRIANGLE, ZOOM, clip="geometry", cache_folder=tmp_path, verbose=False)
        masked = raster.to_numpy(masked=True)
        assert np.ma.getmaskarray(masked)[0, 0]  # top-left corner, outside the triangle
        assert not np.ma.getmaskarray(masked)[-1, raster.width // 2]  # bottom center, inside

    def test_numpy_bbox_is_accepted(self, tmp_path: Path, fake_download: list[str]) -> None:  # noqa: ARG002
        """A NumPy array works like a tuple."""
        raster = elv.get_elev_raster(np.array(BBOX), ZOOM, cache_folder=tmp_path, verbose=False)
        assert raster.data.size > 0

    def test_clip_geometry_needs_a_polygon(self, fake_download: list[str]) -> None:
        """clip='geometry' with a bounding box or a line is an error, raised before downloading."""
        line = {"type": "LineString", "coordinates": [(-124.5, 37.5), (-122.0, 38.0)]}
        for locations in (BBOX, line):
            with pytest.raises(ValueError, match="Polygon"):
                elv.get_elev_raster(locations, ZOOM, clip="geometry", verbose=False)
        assert fake_download == []

    def test_invalid_locations(self) -> None:
        """Neither a box nor a geometry: the error mentions both."""
        with pytest.raises(TypeError, match="geometry"):
            elv.get_elev_raster("France", ZOOM, verbose=False)


class TestAntimeridian:
    """Boxes with min_lon > max_lon cross the antimeridian."""

    def test_raster_is_continuous_across_the_antimeridian(self, tmp_path: Path, fake_download: list[str]) -> None:
        """The tiles from both edges of the world are placed side by side."""
        raster = elv.get_elev_raster((179.0, 1.0, -179.0, 2.0), 3, cache_folder=tmp_path, verbose=False)
        assert sorted(fake_download)[0].endswith("/3/0/3.tif")
        assert sorted(fake_download)[1].endswith("/3/7/3.tif")
        assert raster.bounds is not None
        west, _, east, _ = raster.bounds
        half_world = 20037508.342789244
        assert west < half_world < east
        # Tile 7 (values >= 700) on the left, tile 0 (values < 700) on the right.
        assert raster.data[0, 0] >= 700
        assert raster.data[0, -1] < 700

    def test_same_tile_on_both_sides_at_zoom_0(self, tmp_path: Path, fake_download: list[str]) -> None:
        """At zoom 0 the only tile is used twice, and downloaded once."""
        raster = elv.get_elev_raster((170.0, 1.0, -170.0, 2.0), 0, cache_folder=tmp_path, verbose=False)
        assert len(fake_download) == 1
        assert raster.bounds is not None
        assert raster.bounds[2] > 20037508.342789244

    def test_reprojection_to_wgs84(self, tmp_path: Path, fake_download: list[str]) -> None:  # noqa: ARG002
        """The raster can be reprojected, and keeps longitudes beyond 180°."""
        raster = elv.get_elev_raster(
            (179.0, 1.0, -179.0, 2.0), 5, crs="EPSG:4326", cache_folder=tmp_path, verbose=False
        )
        assert raster.bounds is not None
        assert raster.bounds[0] < 180 < raster.bounds[2]
        assert raster.to_numpy(masked=True).count() > 0

    def test_very_wide_boxes_warn(self, tmp_path: Path, fake_download: list[str]) -> None:  # noqa: ARG002
        """A box wider than 180° is probably a swapped min_lon / max_lon."""
        with pytest.warns(UserWarning, match="Swap them"):
            elv.get_elev_raster((10.0, 1.0, -10.0, 2.0), 0, cache_folder=tmp_path, verbose=False)


class TestResolution:
    """resolution picks the zoom level."""

    def test_resolution_picks_the_zoom(self, tmp_path: Path, fake_download: list[str]) -> None:
        """30 m in California (37.5°) needs zoom 12: zoom 11 gives 30.3 m."""
        elv.get_elev_raster(BBOX, resolution=30, cache_folder=tmp_path, verbose=False)
        assert all("/geotiff/12/" in url for url in fake_download)

    def test_resolution_is_reported(self, fake_download: list[str], capsys: pytest.CaptureFixture[str]) -> None:  # noqa: ARG002
        """The chosen zoom level is shown when verbose."""
        elv.get_elev_raster(BBOX, resolution=1000)
        assert "Using zoom 6" in capsys.readouterr().err

    @pytest.mark.parametrize(
        ("kwargs", "error", "match"),
        [
            ({}, ValueError, "either zoom or resolution"),
            ({"zoom": 5, "resolution": 30}, ValueError, "either zoom or resolution"),
            ({"resolution": -3}, ValueError, "positive"),
            ({"resolution": "30m"}, TypeError, "number of meters"),
        ],
    )
    def test_invalid_combinations(
        self, fake_download: list[str], kwargs: dict[str, Any], error: type[Exception], match: str
    ) -> None:
        """Exactly one of zoom and resolution is needed."""
        with pytest.raises(error, match=match):
            elv.get_elev_raster(BBOX, verbose=False, **kwargs)
        assert fake_download == []
