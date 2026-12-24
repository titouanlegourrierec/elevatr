# Copyright (c) 2025 Titouan Le Gourrierec
"""Get an elevation raster for a bounding box from the AWS Terrain Tiles."""

import sys
from collections.abc import Sequence
from pathlib import Path

from rasterio import CRS

from . import settings
from ._cache import remove_files, resolve_cache_folder, tile_path
from ._download import download_tiles, tile_url
from ._logging import report
from ._raster_ops import merge_tiles
from ._tiles import bbox_to_mercator, estimate_size_gb, tiles_for_bbox
from ._validation import (
    BBox,
    validate_bbox,
    validate_bool,
    validate_crs,
    validate_resampling,
    validate_zoom,
)
from .exceptions import DownloadCancelledError
from .raster import Raster


VALID_CLIPS = ("bbox", "tile")
_WEB_MERCATOR = CRS.from_epsg(3857)


def _is_interactive() -> bool:
    """Return True if the user can answer a question (terminal or Jupyter)."""
    return "ipykernel" in sys.modules or (sys.stdin is not None and sys.stdin.isatty())


def _confirm_download(bbox: BBox, zoom: int) -> None:
    """
    Ask for confirmation before a large download.

    Raises:
        DownloadCancelledError: If the user declines, or if the session is not interactive.

    """
    if not settings.ask_confirmation:
        return
    size = estimate_size_gb(bbox, zoom)
    if size <= settings.min_size_for_confirmation:
        return
    if not _is_interactive():
        msg = (
            f"The estimated download size is {size:.2f} GB, above settings.min_size_for_confirmation "
            f"({settings.min_size_for_confirmation} GB), and confirmation cannot be asked in a non-interactive "
            "session. Set elevatr.settings.ask_confirmation = False to download anyway."
        )
        raise DownloadCancelledError(msg)
    answer = input(f"The estimated download size is {size:.2f} GB. Do you want to continue? [y/N] ")
    if answer.strip().lower() not in {"y", "yes"}:
        msg = "Download cancelled by the user."
        raise DownloadCancelledError(msg)


def get_elev_raster(
    locations: Sequence[float],
    zoom: int,
    crs: object | None = "EPSG:3857",
    clip: str = "bbox",
    cache_folder: str | Path | None = None,
    *,
    use_cache: bool = True,
    delete_cache: bool = True,
    verbose: bool = True,
    resampling: str = "bilinear",
) -> Raster:
    """
    Get an elevation raster for a bounding box, from the AWS Terrain Tiles.

    Args:
        locations (Sequence[float]): Bounding box ``(min_lon, min_lat, max_lon, max_lat)`` in WGS84 (EPSG:4326).
            Boxes crossing the antimeridian are not supported. Latitudes beyond ±85.05° (the limit of the Web
            Mercator tiles) are clamped.
        zoom (int): Zoom level, between 0 and 14. Each level doubles the resolution (and multiplies the number of
            tiles by 4).
        crs (object | None, optional): CRS of the returned raster, by default "EPSG:3857" (Web Mercator, the CRS
            of the tiles, so no reprojection). None also keeps Web Mercator.
        clip (str, optional): ``"bbox"`` to crop the raster to the bounding box (rounded outwards to whole
            pixels), or ``"tile"`` to keep the whole tiles. By default "bbox".
        cache_folder (str | Path | None, optional): Folder for the downloaded tiles, by default
            ``settings.cache_folder``. To change it for every call, set ``elevatr.settings.cache_folder``.
        use_cache (bool, optional): Reuse the tiles already in the cache folder, by default True.
        delete_cache (bool, optional): Delete the tiles downloaded by this call once the raster is built, by
            default True. Files that were already in the cache folder are never deleted, and the folder is only
            removed if this call created it. Set it to False to keep the tiles for later calls.
        verbose (bool, optional): Show a progress bar and progress messages, by default True.
        resampling (str, optional): Resampling method used if the raster is reprojected (see
            ``rasterio.enums.Resampling``), by default "bilinear".

    Returns:
        Raster: The elevation raster.

    Raises:
        TypeError: If an argument has the wrong type.
        ValueError: If an argument has an invalid value.
        DownloadCancelledError: If the estimated download is larger than ``settings.min_size_for_confirmation``
            and the user does not confirm it.
        DownloadError: If a tile cannot be downloaded.

    Examples:
        >>> import elevatr as elv
        >>> raster = elv.get_elev_raster((-5.14, 41.33, 9.56, 51.09), zoom=6)
        >>> raster.show(cmap="terrain")

    """
    # Validate every input before downloading anything.
    bbox = validate_bbox(locations)
    zoom = validate_zoom(zoom)
    dst_crs = validate_crs(crs) if crs is not None else _WEB_MERCATOR
    resampling_method = validate_resampling(resampling)
    if clip not in VALID_CLIPS:
        msg = f"clip must be one of {VALID_CLIPS}, got {clip!r}."
        raise ValueError(msg)
    validate_bool(use_cache, "use_cache")
    validate_bool(delete_cache, "delete_cache")
    validate_bool(verbose, "verbose")
    folder = resolve_cache_folder(cache_folder)

    _confirm_download(bbox, zoom)

    tiles = [(tile_url(zoom, x, y), tile_path(folder, zoom, x, y)) for x, y in tiles_for_bbox(bbox, zoom)]
    paths = [path for _, path in tiles]
    new_files = [path for path in paths if not path.exists()]
    new_folder = not folder.exists()
    try:
        download_tiles(
            tiles,
            use_cache=use_cache,
            verbose=verbose,
            max_workers=settings.max_workers,
            timeout=settings.timeout,
            max_retries=settings.max_retries,
        )
        report("Mosaicing tiles.", verbose=verbose)
        bounds = bbox_to_mercator(bbox) if clip == "bbox" else None
        mosaic, profile, imagery_sources = merge_tiles(paths, bounds)
    finally:
        if delete_cache:
            remove_files(new_files, folder, remove_folder=new_folder)

    raster = Raster(mosaic, profile, imagery_sources=imagery_sources)
    if dst_crs != _WEB_MERCATOR:
        report(f"Reprojecting to {dst_crs}.", verbose=verbose)
        raster.reproject(dst_crs, resampling=resampling_method.name)
    return raster
