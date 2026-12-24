# Copyright (c) 2025 Titouan Le Gourrierec
"""Tests of the tile download, with a fake HTTP session."""

from collections.abc import Iterator
from pathlib import Path

import pytest
import rasterio
import requests
from _helpers import write_tile

from elevatr._download import (
    _parse_imagery_sources,
    download_tile,
    download_tiles,
    make_session,
    tile_url,
)
from elevatr.exceptions import DownloadError


class FakeResponse:
    """A streamed HTTP response."""

    def __init__(self, body: bytes, headers: dict[str, str], status_error: Exception | None = None) -> None:
        self.body = body
        self.headers = headers
        self.status_error = status_error

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def raise_for_status(self) -> None:
        if self.status_error is not None:
            raise self.status_error

    def iter_content(self, chunk_size: int) -> Iterator[bytes]:
        for start in range(0, len(self.body), chunk_size):
            yield self.body[start : start + chunk_size]


class FakeSession:
    """A session that always returns the same response, or raises."""

    def __init__(self, response: FakeResponse | None = None, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.calls: list[str] = []

    def get(self, url: str, **_: object) -> FakeResponse:
        self.calls.append(url)
        if self.error is not None:
            raise self.error
        assert self.response is not None
        return self.response


@pytest.fixture
def tile_bytes(tmp_path: Path) -> bytes:
    """Return the bytes of a valid GeoTIFF tile, without imagery sources."""
    source = tmp_path / "source"
    source.mkdir()
    return write_tile(source / "tile.tif", 2, 1, 1, sources=None).read_bytes()


TIFF_HEADERS = {
    "Content-Type": "image/tiff",
    "x-amz-meta-x-imagery-sources": "gmted/30N060W.tif, etopo1/ETOPO1_Bed_g.tif, gmted/10N060W.tif",
}


def test_tile_url() -> None:
    """Tiles are fetched from the AWS Terrain Tiles bucket."""
    assert tile_url(3, 4, 5) == "https://s3.amazonaws.com/elevation-tiles-prod/geotiff/3/4/5.tif"


def test_parse_imagery_sources() -> None:
    """Only the names of the sources are kept, once each, sorted."""
    assert _parse_imagery_sources(TIFF_HEADERS["x-amz-meta-x-imagery-sources"]) == "etopo1, gmted"
    assert _parse_imagery_sources("") == ""


def test_download_tile_writes_the_tile_with_its_sources(tmp_path: Path, tile_bytes: bytes) -> None:
    """The tile is saved, tagged with its imagery sources, and no temporary file is left."""
    destination = tmp_path / "geotiff_2_1_1.tif"
    session = FakeSession(FakeResponse(tile_bytes, TIFF_HEADERS))

    assert download_tile(session, "https://example/2/1/1.tif", destination, timeout=1) == destination  # ty: ignore[invalid-argument-type]

    with rasterio.open(destination) as dataset:
        assert dataset.tags()["imagery_sources"] == "etopo1, gmted"
    assert sorted(tmp_path.glob("geotiff_*")) == [destination]


@pytest.mark.parametrize(
    ("session", "match"),
    [
        (FakeSession(FakeResponse(b"<html>", {"Content-Type": "text/html"})), "Invalid content type"),
        (FakeSession(error=requests.ConnectionError("Network error")), "Failed to download"),
        (
            FakeSession(FakeResponse(b"", {}, status_error=requests.HTTPError("404 Not Found"))),
            "Failed to download",
        ),
        (FakeSession(FakeResponse(b"not a tiff", {"Content-Type": "image/tiff"})), "not a valid GeoTIFF"),
    ],
)
def test_download_tile_errors_leave_no_file(tmp_path: Path, session: FakeSession, match: str) -> None:
    """A failed download raises a DownloadError and leaves nothing in the cache, not even a partial file."""
    with pytest.raises(DownloadError, match=match):
        download_tile(session, "https://example/2/1/1.tif", tmp_path / "geotiff_2_1_1.tif", timeout=1)  # ty: ignore[invalid-argument-type]
    assert list(tmp_path.iterdir()) == []


def test_download_error_is_a_runtime_error() -> None:
    """DownloadError stays catchable as RuntimeError, as raised by previous versions."""
    assert issubclass(DownloadError, RuntimeError)


def test_download_tiles_skips_cached_tiles(tmp_path: Path, fake_download: list[str]) -> None:
    """With use_cache, only the missing tiles are downloaded."""
    cached = write_tile(tmp_path / "geotiff_1_0_0.tif", 1, 0, 0)
    tiles = [("https://example/1/0/0.tif", cached), ("https://example/1/1/0.tif", tmp_path / "geotiff_1_1_0.tif")]

    downloaded = download_tiles(tiles, use_cache=True, verbose=False, max_workers=4, timeout=1, max_retries=0)

    assert fake_download == ["https://example/1/1/0.tif"]
    assert downloaded == [tmp_path / "geotiff_1_1_0.tif"]


def test_download_tiles_without_cache_downloads_everything(tmp_path: Path, fake_download: list[str]) -> None:
    """Without use_cache, every tile is downloaded again, in a folder created if needed."""
    folder = tmp_path / "new" / "folder"
    tiles = [(f"https://example/2/{x}/1.tif", folder / f"geotiff_2_{x}_1.tif") for x in range(4)]
    write_tile(tmp_path / "unused.tif", 2, 0, 1)

    downloaded = download_tiles(tiles, use_cache=False, verbose=True, max_workers=2, timeout=1, max_retries=0)

    assert sorted(fake_download) == sorted(url for url, _ in tiles)
    assert sorted(downloaded) == sorted(path for _, path in tiles)
    assert all(path.exists() for _, path in tiles)


def test_download_tiles_all_cached(tmp_path: Path, fake_download: list[str]) -> None:
    """Nothing is downloaded when every tile is cached."""
    cached = write_tile(tmp_path / "geotiff_0_0_0.tif", 0, 0, 0)
    downloaded = download_tiles(
        [("https://example/0/0/0.tif", cached)], use_cache=True, verbose=True, max_workers=1, timeout=1, max_retries=0
    )
    assert downloaded == []
    assert fake_download == []


def test_download_tiles_propagates_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The first failure is raised to the caller."""

    def _fail(*_: object, **__: object) -> Path:
        msg = "boom"
        raise DownloadError(msg)

    monkeypatch.setattr("elevatr._download.download_tile", _fail)
    tiles = [(f"https://example/2/{x}/1.tif", tmp_path / f"geotiff_2_{x}_1.tif") for x in range(3)]
    with pytest.raises(DownloadError, match="boom"):
        download_tiles(tiles, use_cache=False, verbose=False, max_workers=2, timeout=1, max_retries=0)


def test_make_session_retries_and_identifies_itself() -> None:
    """The session retries failed requests and sends an elevatr User-Agent."""
    with make_session(pool_size=4, max_retries=5) as session:
        adapter = session.get_adapter("https://s3.amazonaws.com")
        assert adapter.max_retries.total == 5
        assert 503 in adapter.max_retries.status_forcelist
        assert session.headers["User-Agent"].startswith("elevatr/")
