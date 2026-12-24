# Copyright (c) 2025 Titouan Le Gourrierec
"""elevatr - A Python package to simplify downloading and processing elevation data."""

import logging
from importlib.metadata import PackageNotFoundError, version

from . import settings
from ._cache import clear_cache
from ._core import get_elev_raster
from ._points import get_elev_points
from ._profile import Profile, get_elev_profile
from .exceptions import DownloadCancelledError, DownloadError, ElevatrError
from .raster import Raster


__author__ = "Titouan Le Gourrierec"
__license__ = "MIT"

try:
    __version__ = version(__name__)
except PackageNotFoundError:  # pragma: no cover - running from a source tree that is not installed
    __version__ = "0+unknown"

# A library must not configure logging: the application decides where messages go.
logging.getLogger(__name__).addHandler(logging.NullHandler())

__all__ = [
    "DownloadCancelledError",
    "DownloadError",
    "ElevatrError",
    "Profile",
    "Raster",
    "__version__",
    "clear_cache",
    "get_elev_points",
    "get_elev_profile",
    "get_elev_raster",
    "settings",
]
