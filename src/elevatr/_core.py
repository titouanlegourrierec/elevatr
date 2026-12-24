# Copyright (c) 2025 Titouan Le Gourrierec
"""Get an elevation raster for a bounding box or a geometry, from the AWS Terrain Tiles or the Copernicus DEM."""

import sys
import warnings
from collections.abc import Generator, Iterable
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import numpy as np
from rasterio import CRS

from . import _copernicus, settings
from ._cache import remove_files, resolve_cache_folder, tile_path
from ._download import download_tiles, tile_url
from ._geometry import geometry_bounds, is_geometry, polygons, to_geometry
from ._logging import report
from ._raster_ops import merge_tiles
from ._tiles import (
    bbox_to_mercator,
    crosses_antimeridian,
    estimate_size_gb,
    ground_resolution,
    tile_placements,
    tiles_for_bbox,
    zoom_for_resolution,
)
from ._validation import (
    BBox,
    validate_bbox,
    validate_bool,
    validate_crs,
    validate_resampling,
    validate_resolution,
    validate_zoom,
)
from .exceptions import DownloadCancelledError
from .raster import Raster


VALID_CLIPS = ("bbox", "tile", "geometry")
AWS = "aws"
VALID_SOURCES = (AWS, *_copernicus.SOURCES)
_SUSPICIOUS_WIDTH = 180.0


def _is_interactive() -> bool:
    """Return True if the user can answer a question (terminal or Jupyter)."""
    return "ipykernel" in sys.modules or (sys.stdin is not None and sys.stdin.isatty())


def parse_locations(locations: object) -> tuple[BBox, dict[str, Any] | None]:
    """
    Parse a bounding box or a geometry.

    Args:
        locations (object): ``(min_lon, min_lat, max_lon, max_lat)``, or a geometry in WGS84.

    Returns:
        tuple[BBox, dict | None]: The validated bounding box, and the GeoJSON geometry if one was given.

    Raises:
        TypeError: If ``locations`` is neither a bounding box nor a geometry.

    """
    if is_geometry(locations):
        geometry = to_geometry(locations)
        return validate_bbox(geometry_bounds(geometry)), geometry
    if isinstance(locations, np.ndarray):
        locations = list(np.ravel(locations))
    try:
        bbox = validate_bbox(locations)  # ty: ignore[invalid-argument-type]
    except TypeError as e:
        msg = f"{e} locations can also be a geometry (GeoJSON dictionary, shapely geometry, GeoDataFrame...)."
        raise TypeError(msg) from e
    if crosses_antimeridian(bbox) and (bbox[2] + 360 - bbox[0]) > _SUSPICIOUS_WIDTH:
        warnings.warn(
            f"min_lon ({bbox[0]}) is larger than max_lon ({bbox[2]}): the box crosses the antimeridian and is "
            f"{bbox[2] + 360 - bbox[0]:.0f}° wide. Swap them if this is not what you want.",
            UserWarning,
            stacklevel=3,
        )
    return bbox, None


def validate_source(source: str) -> str:
    """Check the name of a data source."""
    if source not in VALID_SOURCES:
        msg = f"source must be one of {VALID_SOURCES}, got {source!r}."
        raise ValueError(msg)
    return source


def _resolve_zoom(zoom: int | None, resolution: float | None, bbox: BBox, *, source: str, verbose: bool) -> int | None:
    """Return the zoom level given, or the one matching the resolution given. None for the Copernicus DEM."""
    if source != AWS:
        if zoom is not None or resolution is not None:
            msg = f"zoom and resolution only apply to source='aws': the {source!r} source has a fixed resolution."
            raise ValueError(msg)
        return None
    if (zoom is None) == (resolution is None):
        msg = "Give either zoom or resolution."
        raise ValueError(msg)
    if zoom is not None:
        return validate_zoom(zoom)
    zoom = zoom_for_resolution(validate_resolution(resolution), bbox)  # ty: ignore[invalid-argument-type]
    latitude = (bbox[1] + bbox[3]) / 2
    report(
        f"Using zoom {zoom}: pixels of {ground_resolution(zoom, latitude):.1f} m at latitude {latitude:.1f}°.",
        verbose=verbose,
    )
    return zoom


def _confirm_download(size: float) -> None:
    """
    Ask for confirmation before a large download.

    Args:
        size (float): The estimated size of the download, in GB.

    Raises:
        DownloadCancelledError: If the user declines, or if the session is not interactive.

    """
    if not settings.ask_confirmation or size <= settings.min_size_for_confirmation:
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


@contextmanager
def terrain_tiles(
    zoom: int,
    tiles: Iterable[tuple[int, int]],
    folder: Path,
    *,
    use_cache: bool,
    delete_cache: bool,
    verbose: bool,
) -> Generator[None, None, None]:
    """
    Download AWS terrain tiles to the cache folder for the duration of a block.

    With ``delete_cache``, the tiles downloaded for the block are deleted at its end, and the folder too if it was
    created for them. Use ``tile_path(folder, zoom, x, y)`` to find a tile.
    """
    downloads = [(tile_url(zoom, x, y), tile_path(folder, zoom, x, y)) for x, y in dict.fromkeys(tiles)]
    new_files = [path for _, path in downloads if not path.exists()]
    new_folder = not folder.exists()
    try:
        download_tiles(
            downloads,
            use_cache=use_cache,
            verbose=verbose,
            max_workers=settings.max_workers,
            timeout=settings.timeout,
            max_retries=settings.max_retries,
        )
        yield
    finally:
        if delete_cache:
            remove_files(new_files, folder, remove_folder=new_folder)


def _load_terrain_tiles(
    bbox: BBox,
    zoom: int,
    folder: Path,
    *,
    clip_to_bbox: bool,
    use_cache: bool,
    delete_cache: bool,
    verbose: bool,
) -> tuple[np.ndarray, dict[str, Any], str]:
    """Download the AWS terrain tiles covering a bounding box, and merge them."""
    # A box crossing the antimeridian uses tiles from both edges of the world, the western ones shifted east.
    placements = tile_placements(bbox, zoom)
    with terrain_tiles(
        zoom, tiles_for_bbox(bbox, zoom), folder, use_cache=use_cache, delete_cache=delete_cache, verbose=verbose
    ):
        report("Mosaicing tiles.", verbose=verbose)
        return merge_tiles(
            [tile_path(folder, zoom, x, y) for x, y, _ in placements],
            bbox_to_mercator(bbox) if clip_to_bbox else None,
            x_shifts=[shift for _, _, shift in placements],
        )


def get_elev_raster(
    locations: object,
    zoom: int | None = None,
    crs: object | None = None,
    clip: str = "bbox",
    cache_folder: str | Path | None = None,
    *,
    resolution: float | None = None,
    source: str = "aws",
    use_cache: bool = True,
    delete_cache: bool = True,
    verbose: bool = True,
    resampling: str = "bilinear",
) -> Raster:
    """
    Get an elevation raster for a bounding box or a geometry.

    Two sources of data are available:

    - ``"aws"`` (the default): the `AWS Terrain Tiles <https://registry.opendata.aws/terrain-tiles/>`_, a mosaic of
      many datasets (SRTM, 3DEP, ETOPO1 for the sea floor...), in Web Mercator, at zoom levels 0 to 14.
    - ``"copernicus"`` and ``"copernicus-90"``: the `Copernicus DEM <https://registry.opendata.aws/copernicus-dem/>`_
      GLO-30 (30 m) and GLO-90 (90 m), a homogeneous global surface model in WGS84. Only the needed part of each
      tile is read, and nothing is cached. There is no data over the sea (NaN).

    Args:
        locations (object): The area, in WGS84 (EPSG:4326): a bounding box ``(min_lon, min_lat, max_lon,
            max_lat)``, or a geometry (GeoJSON dictionary, or an object with a ``__geo_interface__`` such as a
            shapely geometry or a GeoPandas GeoDataFrame). A box with ``min_lon > max_lon`` crosses the
            antimeridian. Latitudes beyond ±85.05° (the limit of the Web Mercator tiles) are clamped.
        zoom (int | None, optional): Zoom level, between 0 and 14. Each level doubles the resolution (and
            multiplies the number of tiles by 4). Give either ``zoom`` or ``resolution``.
        crs (object | None, optional): CRS of the returned raster, by default None: the CRS of the source, so no
            reprojection (EPSG:3857 for ``"aws"``, EPSG:4326 for the Copernicus DEM).
        clip (str, optional): ``"bbox"`` to crop the raster to the bounding box (rounded outwards to whole
            pixels), ``"tile"`` to keep the whole tiles, or ``"geometry"`` to also mask the pixels outside the
            polygons of ``locations`` (see :meth:`Raster.clip`). By default "bbox".
        cache_folder (str | Path | None, optional): Folder for the downloaded AWS tiles, by default
            ``settings.cache_folder``. To change it for every call, set ``elevatr.settings.cache_folder``.
        resolution (float | None, optional): The wanted size of a pixel on the ground, in meters, instead of a
            zoom level: the lowest zoom level whose pixels are at most this size everywhere in the area is used
            (zoom 14, about 5 m at the equator, is the finest). The real precision of the data depends on its
            sources: often about 30 m outside the United States.
        source (str, optional): ``"aws"``, ``"copernicus"`` or ``"copernicus-90"``, by default "aws". zoom and
            resolution only apply to ``"aws"``.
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

        Pixels of 30 m at most, whatever the zoom level:

        >>> raster = elv.get_elev_raster((6.8, 45.8, 6.9, 45.9), resolution=30)

        The Copernicus DEM, at 30 m:

        >>> raster = elv.get_elev_raster((6.8, 45.8, 6.9, 45.9), source="copernicus")

        A polygon, here a GeoDataFrame, with the pixels outside masked:

        >>> raster = elv.get_elev_raster(gdf, zoom=10, clip="geometry")

    """
    # Validate every input before downloading anything.
    bbox, geometry = parse_locations(locations)
    validate_bool(verbose, "verbose")
    source = validate_source(source)
    zoom = _resolve_zoom(zoom, resolution, bbox, source=source, verbose=verbose)
    dst_crs = validate_crs(crs) if crs is not None else None
    resampling_method = validate_resampling(resampling)
    if clip not in VALID_CLIPS:
        msg = f"clip must be one of {VALID_CLIPS}, got {clip!r}."
        raise ValueError(msg)
    if clip == "geometry" and (geometry is None or not polygons(geometry)):
        msg = 'clip="geometry" needs locations with a Polygon or MultiPolygon.'
        raise ValueError(msg)
    validate_bool(use_cache, "use_cache")
    validate_bool(delete_cache, "delete_cache")
    folder = resolve_cache_folder(cache_folder)

    if zoom is None:
        _confirm_download(_copernicus.estimate_size_gb(bbox, source))
        mosaic, profile, imagery_sources = _copernicus.load(bbox, source, clip_to_bbox=clip != "tile", verbose=verbose)
    else:
        _confirm_download(estimate_size_gb(bbox, zoom))
        mosaic, profile, imagery_sources = _load_terrain_tiles(
            bbox,
            zoom,
            folder,
            clip_to_bbox=clip != "tile",
            use_cache=use_cache,
            delete_cache=delete_cache,
            verbose=verbose,
        )

    raster = Raster(mosaic, profile, imagery_sources=imagery_sources)
    if dst_crs is not None and dst_crs != CRS.from_user_input(raster.crs):
        report(f"Reprojecting to {dst_crs}.", verbose=verbose)
        raster.reproject(dst_crs, resampling=resampling_method.name)
    if clip == "geometry" and geometry is not None:
        raster.clip(geometry)
    return raster
