# Copyright (c) 2025 Titouan Le Gourrierec
"""Location and cleanup of the files elevatr writes to its cache folder."""

import contextlib
from collections.abc import Iterable
from pathlib import Path

from . import settings


# Every file elevatr writes in a cache folder matches one of these patterns. Nothing else is ever deleted.
_CACHE_PATTERNS = (
    "geotiff_*_*_*.tif",  # terrain tiles
    "geotiff_*_*_*.tif.*.part",  # interrupted downloads
    "basemap_*.png",  # 3D textures
    "raster_*.obj",  # 3D models
    "raster_*.mtl",  # 3D materials
    "render_*.png",  # 3D renders
)


def resolve_cache_folder(cache_folder: str | Path | None) -> Path:
    """
    Return the cache folder to use.

    Args:
        cache_folder (str | Path | None): The folder given by the user, or None to use ``settings.cache_folder``.

    Returns:
        Path: The cache folder.

    Raises:
        TypeError: If ``cache_folder`` is neither None, a string nor a path.

    """
    if cache_folder is None:
        cache_folder = settings.cache_folder
    if not isinstance(cache_folder, (str, Path)):
        msg = "cache_folder must be a string or a pathlib.Path."
        raise TypeError(msg)
    return Path(cache_folder).expanduser()


def tile_path(cache_folder: Path, zoom: int, x: int, y: int) -> Path:
    """
    Return the path of a cached terrain tile.

    Args:
        cache_folder (Path): The cache folder.
        zoom (int): Zoom level of the tile.
        x (int): Column of the tile.
        y (int): Row of the tile.

    Returns:
        Path: The path of the tile in the cache.

    """
    return cache_folder / f"geotiff_{zoom}_{x}_{y}.tif"


def remove_files(paths: Iterable[Path], cache_folder: Path, *, remove_folder: bool) -> None:
    """
    Delete files, and optionally the cache folder if it is left empty.

    Args:
        paths (Iterable[Path]): The files to delete. Missing files are ignored.
        cache_folder (Path): The cache folder.
        remove_folder (bool): Whether to remove the cache folder if it is left empty.

    """
    for path in paths:
        path.unlink(missing_ok=True)
    if remove_folder:
        with contextlib.suppress(OSError):  # not empty, or already gone
            cache_folder.rmdir()


def clear_cache(cache_folder: str | Path | None = None) -> None:
    """
    Delete the files elevatr stored in a cache folder.

    Only the files elevatr creates (terrain tiles, basemaps, 3D models and renders) are deleted: other files in the
    folder are left untouched. The folder itself is removed if it is left empty.

    Args:
        cache_folder (str | Path | None, optional): The cache folder, by default ``settings.cache_folder``.

    Examples:
        >>> import elevatr as elv
        >>> elv.clear_cache()

    """
    folder = resolve_cache_folder(cache_folder)
    if not folder.is_dir():
        return
    files = {path for pattern in _CACHE_PATTERNS for path in folder.glob(pattern) if path.is_file()}
    remove_files(files, folder, remove_folder=True)
