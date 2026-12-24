# Copyright (c) 2025 Titouan Le Gourrierec
"""Download of terrain tiles from the AWS Terrain Tiles dataset."""

import os
import tempfile
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import rasterio
import requests
from requests.adapters import HTTPAdapter
from tqdm import tqdm
from urllib3.util.retry import Retry

from ._logging import report
from .exceptions import DownloadError


BASE_URL = "https://s3.amazonaws.com/elevation-tiles-prod/geotiff"
CHUNK_SIZE = 1 << 16  # 64 KiB
IMAGERY_SOURCES_TAG = "imagery_sources"

try:
    USER_AGENT = f"elevatr/{version('elevatr')}"
except PackageNotFoundError:  # pragma: no cover
    USER_AGENT = "elevatr"


def tile_url(zoom: int, x: int, y: int) -> str:
    """
    Return the URL of a terrain tile.

    Args:
        zoom (int): Zoom level of the tile.
        x (int): Column of the tile.
        y (int): Row of the tile.

    Returns:
        str: The URL of the tile.

    """
    return f"{BASE_URL}/{zoom}/{x}/{y}.tif"


def make_session(*, pool_size: int, max_retries: int) -> requests.Session:
    """
    Create an HTTP session that reuses connections and retries failed requests.

    Args:
        pool_size (int): Number of connections kept open, at least the number of parallel downloads.
        max_retries (int): Number of retries on connection errors and on 429 and 5xx responses.

    Returns:
        requests.Session: The session.

    """
    retry = Retry(
        total=max_retries,
        backoff_factor=0.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET", "HEAD"}),
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=pool_size, pool_maxsize=pool_size)
    session = requests.Session()
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers["User-Agent"] = USER_AGENT
    return session


def _parse_imagery_sources(header: str) -> str:
    """
    Turn the ``x-amz-meta-x-imagery-sources`` header into a short list of source names.

    Args:
        header (str): The header, such as ``"gmted/30N060W.tif, etopo1/ETOPO1_Bed_g.tif"``.

    Returns:
        str: The sorted source names, such as ``"etopo1, gmted"``.

    """
    sources = {source.split("/")[0].strip() for source in header.split(",")}
    return ", ".join(sorted(source for source in sources if source))


def download_tile(session: requests.Session, url: str, destination: Path, *, timeout: float) -> Path:
    """
    Download a tile.

    The tile is first written to a temporary file, then moved to ``destination``: an interrupted download never
    leaves a corrupt tile in the cache.

    Args:
        session (requests.Session): The HTTP session.
        url (str): The URL of the tile.
        destination (Path): Where to save the tile.
        timeout (float): Timeout of the request, in seconds.

    Returns:
        Path: ``destination``.

    Raises:
        DownloadError: If the request fails or the response is not a GeoTIFF.

    """
    fd, tmp_name = tempfile.mkstemp(dir=destination.parent, prefix=f"{destination.name}.", suffix=".part")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as file, session.get(url, stream=True, timeout=timeout) as response:
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "")
            if not content_type.startswith("image/tif"):
                msg = f"Invalid content type {content_type!r} for {url}"
                raise DownloadError(msg)
            imagery_sources = _parse_imagery_sources(response.headers.get("x-amz-meta-x-imagery-sources", ""))
            for chunk in response.iter_content(chunk_size=CHUNK_SIZE):
                file.write(chunk)

        # Keep the imagery sources with the tile, so that cached tiles still know where they come from.
        try:
            with rasterio.open(tmp_path, "r+") as dataset:
                dataset.update_tags(**{IMAGERY_SOURCES_TAG: imagery_sources})
        except Exception as e:
            msg = f"The file downloaded from {url} is not a valid GeoTIFF: {e}"
            raise DownloadError(msg) from e

        tmp_path.replace(destination)
    except requests.RequestException as e:
        msg = f"Failed to download {url}: {e}"
        raise DownloadError(msg) from e
    finally:
        tmp_path.unlink(missing_ok=True)
    return destination


def download_tiles(
    tiles: Sequence[tuple[str, Path]],
    *,
    use_cache: bool,
    verbose: bool,
    max_workers: int,
    timeout: float,
    max_retries: int,
) -> list[Path]:
    """
    Download tiles in parallel.

    Args:
        tiles (Sequence[tuple[str, Path]]): ``(url, destination)`` of each tile.
        use_cache (bool): If True, tiles already in the cache are not downloaded again.
        verbose (bool): If True, show a progress bar.
        max_workers (int): Number of tiles downloaded in parallel.
        timeout (float): Timeout of each request, in seconds.
        max_retries (int): Number of retries of each request.

    Returns:
        list[Path]: The paths of the tiles that were downloaded (not the ones taken from the cache).

    Raises:
        DownloadError: If a tile cannot be downloaded. The other downloads are cancelled.

    """
    to_download = [(url, path) for url, path in tiles if not (use_cache and path.exists())]
    if not to_download:
        report("All tiles retrieved from cache.", verbose=verbose)
        return []

    for folder in {path.parent for _, path in to_download}:
        folder.mkdir(parents=True, exist_ok=True)

    workers = max(1, min(max_workers, len(to_download)))
    downloaded: list[Path] = []
    with (
        make_session(pool_size=workers, max_retries=max_retries) as session,
        ThreadPoolExecutor(max_workers=workers) as pool,
        tqdm(total=len(to_download), desc="Downloading tiles", unit="tile", disable=not verbose) as progress,
    ):
        futures = [pool.submit(download_tile, session, url, path, timeout=timeout) for url, path in to_download]
        try:
            for future in as_completed(futures):
                downloaded.append(future.result())
                progress.update()
        except BaseException:
            for future in futures:
                future.cancel()
            raise
    return downloaded
