# Copyright (c) 2025 Titouan Le Gourrierec
"""The Raster class: an elevation grid with its georeferencing, and tools to display, export and reproject it."""

from __future__ import annotations

import hashlib
import json
import numbers
import shutil
import warnings
from contextlib import nullcontext
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast, overload

import matplotlib.pyplot as plt
import numpy as np
import pyproj
import rasterio
import rasterio.shutil  # ty: ignore[unresolved-import] - compiled module
from mpl_toolkits.axes_grid1 import make_axes_locatable
from pyproj import Geod, Transformer
from rasterio import CRS
from rasterio.errors import WindowError
from rasterio.features import geometry_mask
from rasterio.io import MemoryFile
from rasterio.plot import plotting_extent
from rasterio.transform import Affine, array_bounds
from rasterio.windows import Window, from_bounds

from ._cache import clear_cache, resolve_cache_folder
from ._contours import contour_levels, contour_lines, to_feature_collection
from ._export import write_glb, write_stl
from ._geometry import geometry_bounds, polygons, to_geometry, transform_geometry
from ._logging import report
from ._mesh import build_mesh, write_obj
from ._raster_ops import default_nodata, reproject_data
from ._render3d import (
    VIDEO_SUFFIXES,
    animate_mesh,
    check_3d_dependencies,
    download_basemap,
    render_mesh,
    show_interactive,
)
from ._terrain import aspect as terrain_aspect
from ._terrain import gradient
from ._terrain import hillshade as terrain_hillshade
from ._terrain import slope as terrain_slope
from ._tiles import MAX_MERCATOR_LATITUDE, WORLD_WIDTH
from ._validation import validate_crs, validate_resampling


if TYPE_CHECKING:
    from collections.abc import Sequence

    import matplotlib.colors as mcolors
    import xarray as xr
    from matplotlib.axes import Axes
    from matplotlib.figure import Figure


VALID_COMPRESSIONS = (None, "lzw", "packbits", "deflate", "zstd", "lzma")
# Keys of the rasterio profile written to GeoTIFF files.
_PROFILE_KEYS = ("driver", "dtype", "count", "height", "width", "crs", "transform", "nodata")
_WEB_MERCATOR = CRS.from_epsg(3857)
_GEOD = Geod(ellps="WGS84")


def _world_width(crs: object) -> float | None:
    """Return the width of the world in the units of a CRS, if it is Web Mercator or geographic."""
    crs = CRS.from_user_input(crs)
    if crs == _WEB_MERCATOR:
        return WORLD_WIDTH
    if crs.is_geographic:
        return 360.0
    return None


def _short_hash(*parts: object) -> str:
    digest = hashlib.sha256()
    for part in parts:
        digest.update(part if isinstance(part, bytes) else repr(part).encode())
    return digest.hexdigest()[:20]


class Raster:
    """
    A single-band elevation raster and its georeferencing.

    Rasters are usually created by :func:`elevatr.get_elev_raster`, but they can also be built from any array and
    rasterio profile.

    Args:
        data (np.ndarray): The elevation grid, with shape ``(height, width)`` or ``(1, height, width)``.
        meta (dict[str, Any]): A rasterio profile, with at least ``crs`` and ``transform`` for georeferencing.
        imagery_sources (str | None, optional): The data sources of the raster, such as ``"etopo1, gmted"``.

    Raises:
        ValueError: If ``data`` is not a single-band grid.

    Examples:
        >>> import elevatr as elv
        >>> raster = elv.get_elev_raster((6.8, 45.8, 6.9, 45.9), zoom=10)
        >>> raster.show(cmap="terrain")
        >>> raster.to_tif("mont_blanc.tif")

    """

    def __init__(self, data: np.ndarray, meta: dict[str, Any], imagery_sources: str | None = None) -> None:
        """Create a raster from an array and a rasterio profile."""
        meta = dict(meta)
        sources = meta.pop("imagery_sources", None)
        meta.pop("bounds", None)  # derived from the transform, and not a valid GeoTIFF creation option
        meta.setdefault("driver", "GTiff")
        self.meta: dict[str, Any] = meta
        self.data = data
        self.imagery_sources: str | None = imagery_sources if imagery_sources is not None else sources

    # ------------------------------------------------------------------ data and metadata

    @property
    def data(self) -> np.ndarray:
        """The elevation grid, with shape ``(height, width)``."""
        return self._data

    @data.setter
    def data(self, value: np.ndarray) -> None:
        array = np.asarray(value)
        if array.ndim == 3 and array.shape[0] == 1:  # noqa: PLR2004
            array = array[0]
        if array.ndim != 2:  # noqa: PLR2004
            msg = f"Raster data must be a single-band grid of shape (height, width), got shape {array.shape}."
            raise ValueError(msg)
        self._data = array
        self.meta.update(count=1, height=array.shape[0], width=array.shape[1], dtype=array.dtype.name)

    @property
    def driver(self) -> str:
        """The GDAL driver used to write the raster."""
        return self.meta["driver"]

    @property
    def count(self) -> int:
        """The number of bands, always 1."""
        return 1

    @property
    def height(self) -> int:
        """The number of rows."""
        return self._data.shape[0]

    @property
    def width(self) -> int:
        """The number of columns."""
        return self._data.shape[1]

    @property
    def dtype(self) -> str:
        """The data type of the values, such as ``"int16"``."""
        return self._data.dtype.name

    @property
    def crs(self) -> Any | None:  # noqa: ANN401
        """The coordinate reference system, or None if unknown."""
        return self.meta.get("crs")

    @property
    def transform(self) -> Any | None:  # noqa: ANN401
        """The affine transform from pixel to CRS coordinates, or None if unknown."""
        return self.meta.get("transform")

    @property
    def nodata(self) -> float | None:
        """The value of missing pixels, or None if every pixel is valid."""
        return self.meta.get("nodata")

    @property
    def bounds(self) -> tuple[float, float, float, float] | None:
        """``(min_x, min_y, max_x, max_y)`` in the raster CRS."""
        if self.transform is None:
            return None
        west, south, east, north = array_bounds(self.height, self.width, self.transform)
        return float(west), float(south), float(east), float(north)

    @property
    def resolution(self) -> dict[str, Any]:
        """The pixel size: ``{"x": ..., "y": ..., "unit": ...}``, in the units of the CRS."""
        if self.transform is None:
            return {"x": None, "y": None, "unit": "unknown"}
        unit = pyproj.CRS.from_user_input(self.crs).axis_info[0].unit_name if self.crs else "unknown"
        return {"x": abs(self.transform.a), "y": abs(self.transform.e), "unit": unit}

    def __repr__(self) -> str:
        """Return a short description of the raster."""
        crs = self.crs.to_string() if hasattr(self.crs, "to_string") else self.crs
        res = self.resolution
        resolution = f"{res['x']:.6g} {res['unit']}" if res["x"] is not None else "unknown"
        return (
            f"Raster(shape=({self.height}, {self.width}), dtype={self.dtype}, crs={crs}, "
            f"resolution={resolution}, bounds={self.bounds})"
        )

    def copy(self) -> Raster:
        """
        Return a copy of the raster.

        Returns:
            Raster: A raster with its own copy of the data and metadata.

        """
        return Raster(self._data.copy(), dict(self.meta), self.imagery_sources)

    def _valid_mask(self) -> np.ndarray:
        """Return a boolean grid, True where the pixel holds a value."""
        valid = np.ones(self._data.shape, dtype=bool)
        if np.issubdtype(self._data.dtype, np.floating):
            valid &= ~np.isnan(self._data)
        if self.nodata is not None and not np.isnan(self.nodata):
            valid &= self._data != self.nodata
        return valid

    def _elevation(self, *, clip_zero: bool) -> np.ndarray:
        """Return the data as float32, with NaN for missing pixels and, if ``clip_zero``, for negative values."""
        data = self._data.astype(np.float32)
        data[~self._valid_mask()] = np.nan
        if clip_zero:
            data[data < 0] = np.nan
        return data

    # ------------------------------------------------------------------ export

    @overload
    def to_numpy(self, *, masked: Literal[False] = False) -> np.ndarray: ...

    @overload
    def to_numpy(self, *, masked: Literal[True]) -> np.ma.MaskedArray: ...

    def to_numpy(self, *, masked: bool = False) -> np.ndarray | np.ma.MaskedArray:
        """
        Return the raster data as a NumPy array.

        Args:
            masked (bool, optional): If True, return a masked array where missing pixels (``nodata``) are masked.

        Returns:
            np.ndarray: The elevation grid, with shape ``(height, width)``.

        """
        if masked:
            return np.ma.masked_array(self._data, mask=~self._valid_mask())
        return self._data

    def to_tif(self, path: str | Path, compress: str | None = None, *, cog: bool = False) -> None:
        """
        Write the raster to a GeoTIFF file.

        Args:
            path (str | Path): The file to write.
            compress (str | None, optional): The compression, by default None. Options are:

                - None: no compression
                - "lzw": Lempel-Ziv-Welch, lossless, good for general use
                - "packbits": simple and fast, but less efficient
                - "deflate": lossless, balances speed and compression ratio
                - "zstd": lossless, high compression ratio and fast decompression
                - "lzma": lossless, very high compression ratio but slower

            cog (bool, optional): Write a Cloud Optimized GeoTIFF: tiled, with overviews, readable over HTTP by
                reading only the needed parts. By default False. Without ``compress``, LZW is used.

        Raises:
            ValueError: If the compression is not valid.

        Examples:
            >>> raster.to_tif("elevation.tif", compress="deflate", cog=True)

        """
        if isinstance(compress, str):
            compress = compress.lower()
        if compress not in VALID_COMPRESSIONS:
            msg = f"Invalid compression type: {compress}. Valid options are {list(VALID_COMPRESSIONS)}"
            raise ValueError(msg)

        profile = {key: self.meta[key] for key in _PROFILE_KEYS if self.meta.get(key) is not None}
        profile["driver"] = "GTiff"
        if compress is not None and not cog:
            profile["compress"] = compress

        with MemoryFile() if cog else nullcontext() as memfile:
            target = memfile.name if memfile is not None else path
            with rasterio.open(target, "w", **profile) as dst:
                dst.write(self._data, 1)
                if self.imagery_sources:
                    dst.update_tags(imagery_sources=self.imagery_sources)
            if memfile is not None:
                rasterio.shutil.copy(memfile.name, path, driver="COG", compress=compress or "lzw")  # ty: ignore[unresolved-attribute]

    # ------------------------------------------------------------------ processing

    def reproject(self, crs: object, *, resampling: str = "bilinear") -> Raster:
        """
        Reproject the raster to another coordinate reference system, in place.

        Args:
            crs (object): The target CRS, such as ``"EPSG:4326"``, an EPSG code or a ``pyproj.CRS``.
            resampling (str, optional): The resampling method of ``rasterio.enums.Resampling``, by default
                ``"bilinear"``. Use ``"nearest"`` to keep the original values.

        Returns:
            Raster: The raster itself, to chain calls. Use ``raster.copy().reproject(...)`` to keep the original.

        Raises:
            ValueError: If the CRS or the resampling method is invalid, or if the raster is not georeferenced.

        """
        dst_crs = validate_crs(crs)
        method = validate_resampling(resampling)
        if self.crs is None or self.transform is None:
            msg = "The raster has no CRS or transform: it cannot be reprojected."
            raise ValueError(msg)
        if CRS.from_user_input(self.crs) == dst_crs:
            return self

        data, self.meta = reproject_data(self._data, self.meta, dst_crs, method)
        self.data = data
        return self

    def clip(self, geometry: object, *, crop: bool = True, all_touched: bool = False) -> Raster:
        """
        Mask the pixels outside a polygon, in place.

        Args:
            geometry (object): The area to keep, in WGS84 (EPSG:4326): a GeoJSON dictionary or an object with a
                ``__geo_interface__``, such as a shapely polygon or a GeoPandas GeoDataFrame (converted to WGS84).
                Only its polygons are used.
            crop (bool, optional): Also crop the raster to the bounding box of the geometry, by default True.
            all_touched (bool, optional): Keep every pixel touched by the geometry, not only the pixels whose
                center is inside, by default False.

        Returns:
            Raster: The raster itself, to chain calls.

        Raises:
            TypeError: If ``geometry`` is not a geometry.
            ValueError: If the geometry has no polygon, if it does not intersect the raster, or if the raster is
                not georeferenced.

        Examples:
            >>> area = {"type": "Polygon", "coordinates": [[(6.8, 45.8), (6.9, 45.8), (6.85, 45.9), (6.8, 45.8)]]}
            >>> raster.clip(area)

        """
        if self.crs is None or self.transform is None:
            msg = "The raster has no CRS or transform: it cannot be clipped."
            raise ValueError(msg)
        shapes = polygons(to_geometry(geometry))
        if not shapes:
            msg = "The geometry has no Polygon or MultiPolygon to clip with."
            raise ValueError(msg)

        to_crs = Transformer.from_crs("EPSG:4326", self.crs, always_xy=True)
        west, _, east, _ = self.bounds or (0, 0, 0, 0)
        world_width = _world_width(self.crs)

        def _project(lon: np.ndarray, lat: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            if CRS.from_user_input(self.crs).is_geographic:
                x, y = np.asarray(lon, dtype=np.float64), np.asarray(lat, dtype=np.float64)
            else:
                x, y = to_crs.transform(lon, np.clip(lat, -MAX_MERCATOR_LATITUDE, MAX_MERCATOR_LATITUDE))
                x = np.asarray(x)
            # A raster crossing the antimeridian extends beyond the edge of the world: move the points there.
            if world_width is not None and east > world_width / 2:
                x = np.where(x < west, x + world_width, x)
            return x, np.asarray(y)

        projected = [transform_geometry(shape, _project) for shape in shapes]

        if crop:
            min_x, min_y, max_x, max_y = geometry_bounds({"type": "GeometryCollection", "geometries": projected})
            window = (
                from_bounds(min_x, min_y, max_x, max_y, self.transform)
                .round_offsets(op="floor")
                .round_lengths(op="ceil")
            )
            try:
                window = window.intersection(Window.from_slices((0, self.height), (0, self.width)))
            except WindowError as e:
                msg = "The geometry does not intersect the raster."
                raise ValueError(msg) from e
            row, col = int(window.row_off), int(window.col_off)
            height, width = int(np.ceil(window.height)), int(np.ceil(window.width))
            transform = self.transform * Affine.translation(col, row)
            self.meta["transform"] = transform
            self.data = self._data[row : row + height, col : col + width]

        outside = geometry_mask(
            projected, out_shape=self._data.shape, transform=self.transform, all_touched=all_touched
        )
        if outside.all():
            msg = "The geometry does not cover any pixel of the raster."
            raise ValueError(msg)
        if self.nodata is None:
            self.meta["nodata"] = default_nodata(self._data.dtype)
        data = self._data.copy()
        data[outside] = self.nodata
        self.data = data
        return self

    @property
    def ground_resolution(self) -> float:
        """
        The size of a pixel on the ground, in meters, at the center of the raster.

        Unlike :attr:`resolution`, this is correct for geographic CRS (degrees) and for Web Mercator, whose meters
        are stretched away from the equator.

        """
        dx, dy = self._pixel_ground_size()
        return (dx + dy) / 2

    def _pixel_ground_size(self) -> tuple[float, float]:
        """Return the width and height of a pixel on the ground, in meters, at the center of the raster."""
        if self.transform is None:
            msg = "The raster has no transform: its resolution is not defined."
            raise ValueError(msg)
        if self.crs is None:  # assume the units are meters
            return abs(self.transform.a), abs(self.transform.e)

        to_lonlat = Transformer.from_crs(self.crs, "EPSG:4326", always_xy=True)
        a, b, c, d, e, f = tuple(self.transform)[:6]
        row, col = self.height / 2, self.width / 2
        pixels = [(col, row), (col + 1, row), (col, row + 1)]
        points = [(c + a * x + b * y, f + d * x + e * y) for x, y in pixels]
        (lon0, lat0), (lon1, lat1), (lon2, lat2) = (to_lonlat.transform(x, y) for x, y in points)
        dx = _GEOD.inv(lon0, lat0, lon1, lat1)[2]
        dy = _GEOD.inv(lon0, lat0, lon2, lat2)[2]
        return float(dx), float(dy)

    # ------------------------------------------------------------------ terrain analysis

    def _derived(self, values: np.ndarray) -> Raster:
        """Return a float32 raster on the same grid, with NaN for missing values."""
        return Raster(values.astype(np.float32), {**self.meta, "nodata": np.nan}, self.imagery_sources)

    def _gradient(self, z_factor: float = 1.0) -> tuple[np.ndarray, np.ndarray]:
        """Return the gradients of the elevation towards the east and the north, in meters per meter."""
        if self.transform is None:
            msg = "The raster has no transform: its slopes are not defined."
            raise ValueError(msg)
        elevation = self._elevation(clip_zero=False)
        east, north = gradient(elevation, self.transform, self.crs)
        missing = np.isnan(elevation)
        east[missing] = north[missing] = np.nan
        return east * z_factor, north * z_factor

    def slope(self, units: str = "degrees") -> Raster:
        """
        Compute the slope of the terrain.

        Distances are measured on the ground, so the slope is correct whatever the CRS (Web Mercator, degrees...).

        Args:
            units (str, optional): ``"degrees"`` (0 to 90) or ``"percent"`` (100 for 45°), by default "degrees".

        Returns:
            Raster: The slope, as float32 with NaN for missing values.

        Raises:
            ValueError: If ``units`` is invalid, or if the raster is not georeferenced or smaller than 2 x 2.

        Examples:
            >>> raster.slope().show(cmap="magma")

        """
        return self._derived(terrain_slope(*self._gradient(), units=units))

    def aspect(self) -> Raster:
        """
        Compute the direction the slopes face, in degrees clockwise from the north.

        0 is a slope facing north, 90 east, 180 south and 270 west. Flat pixels are NaN.

        Returns:
            Raster: The aspect, as float32 with NaN for missing values.

        Examples:
            >>> raster.aspect().show(cmap="twilight")

        """
        return self._derived(terrain_aspect(*self._gradient()))

    def hillshade(self, azimuth: float = 315.0, altitude: float = 45.0, *, z_factor: float = 1.0) -> Raster:
        """
        Compute the shaded relief: the illumination of the terrain by a distant light.

        Args:
            azimuth (float, optional): The direction of the light, in degrees clockwise from the north, by default
                315 (north-west, the cartographic convention).
            altitude (float, optional): The height of the light above the horizon, between 0 and 90 degrees, by
                default 45.
            z_factor (float, optional): Vertical exaggeration, by default 1. Use more to bring out a flat terrain.

        Returns:
            Raster: The illumination, from 0 (shadow) to 255 (facing the light), as float32 with NaN for missing
                values.

        Examples:
            >>> raster.hillshade().show(cmap="gray")

        """
        for name, value in (("azimuth", azimuth), ("altitude", altitude), ("z_factor", z_factor)):
            if isinstance(value, bool) or not isinstance(value, numbers.Real):
                msg = f"{name} must be a number, got {value!r}."
                raise TypeError(msg)
        if not 0 <= altitude <= 90:  # noqa: PLR2004
            msg = f"altitude must be between 0 and 90 degrees, got {altitude}."
            raise ValueError(msg)
        return self._derived(terrain_hillshade(*self._gradient(z_factor), azimuth=azimuth, altitude=altitude))

    def contours(
        self,
        interval: float | None = None,
        *,
        levels: Sequence[float] | None = None,
        crs: object | None = "EPSG:4326",
        file_path: str | Path | None = None,
    ) -> dict[str, Any]:
        """
        Trace the contour lines of the elevation, as GeoJSON.

        Args:
            interval (float | None, optional): The spacing of the lines, in meters: every multiple of it within the
                range of the data. By default, about 10 round values.
            levels (Sequence[float] | None, optional): The elevations of the lines, instead of ``interval``.
            crs (object | None, optional): The CRS of the coordinates, by default "EPSG:4326" as GeoJSON requires.
                None keeps the CRS of the raster.
            file_path (str | Path | None, optional): Also write the lines to this GeoJSON file.

        Returns:
            dict[str, Any]: A GeoJSON FeatureCollection with one MultiLineString per level, whose ``elevation``
                property is the level. Lines stop at missing pixels.

        Raises:
            TypeError: If ``interval`` or ``levels`` are not numbers.
            ValueError: If both are given, if ``interval`` is not positive, or if the raster is not georeferenced.

        Examples:
            >>> lines = raster.contours(100, file_path="contours.geojson")
            >>> gdf = geopandas.GeoDataFrame.from_features(lines, crs="EPSG:4326")

        """
        if self.transform is None:
            msg = "The raster has no transform: its contour lines cannot be placed."
            raise ValueError(msg)
        elevation = self._elevation(clip_zero=False)
        lines = contour_lines(elevation, self.transform, contour_levels(elevation, interval, levels))
        transform_xy = None
        if crs is not None and self.crs is not None and validate_crs(crs) != CRS.from_user_input(self.crs):
            transform_xy = Transformer.from_crs(self.crs, validate_crs(crs), always_xy=True).transform
        collection = to_feature_collection(lines, transform_xy)
        if file_path is not None:
            Path(file_path).write_text(json.dumps(collection), encoding="utf-8")
        return collection

    # ------------------------------------------------------------------ 2D display

    def show(
        self,
        cmap: str | mcolors.Colormap | None = "viridis",
        figsize: tuple[float, float] | None = (10, 10),
        *,
        clip_zero: bool = False,
        clip_color: str | None = "white",
        show_extras: bool = True,
        file_path: str | Path | None = None,
        ax: Axes | None = None,
        hillshade: bool = False,
        **kwargs: Any,  # noqa: ANN401
    ) -> Axes:
        """
        Display the raster as an image.

        Missing pixels (``nodata``) are drawn with ``clip_color``.

        Args:
            cmap (str | Colormap | None, optional): The colormap, by default "viridis".
            figsize (tuple[float, float] | None, optional): The size of the figure, by default (10, 10). Ignored
                when ``ax`` is given.
            clip_zero (bool, optional): Whether to hide values below 0 (sea), by default False.
            clip_color (str | None, optional): The color of hidden and missing pixels, by default "white".
            show_extras (bool, optional): Whether to show the colorbar and the axes, by default True.
            file_path (str | Path | None, optional): Save the image to this file, by default None.
            ax (Axes | None, optional): Draw on these axes instead of a new figure. ``plt.show()`` is then left to
                the caller.
            hillshade (bool, optional): Draw the shaded relief over the colors, by default False.
            **kwargs: Other arguments passed to ``matplotlib.pyplot.imshow``.

        Returns:
            Axes: The axes of the image.

        """
        data = self._elevation(clip_zero=clip_zero)
        colormap = plt.get_cmap(cmap).with_extremes(bad=clip_color or "white")

        own_figure = ax is None
        if ax is None:
            fig, ax = plt.subplots(figsize=figsize)
        else:
            fig = cast("Figure", ax.figure)

        extent = plotting_extent(data, self.transform) if self.transform is not None else None
        image = ax.imshow(data, extent=extent, cmap=colormap, **kwargs)
        if hillshade:
            shade = self.hillshade().data
            shade[np.isnan(data)] = np.nan
            ax.imshow(shade, extent=extent, cmap="gray", alpha=0.4, interpolation=kwargs.get("interpolation"))

        if show_extras:
            divider = make_axes_locatable(ax)
            colorbar_axes = divider.append_axes("right", size="3%", pad=0.05)
            fig.colorbar(image, cax=colorbar_axes)
        else:
            ax.axis("off")

        if file_path:
            fig.savefig(file_path, bbox_inches="tight", pad_inches=0, dpi=300)

        if own_figure:
            plt.show()
        return ax

    # ------------------------------------------------------------------ 3D

    def to_obj(
        self,
        output_path: str | Path,
        *,
        clip_zero: bool = False,
        zscale: float = 1.0,
        solid: bool = False,
        texture_path: str | Path | None = None,
    ) -> None:
        """
        Write the raster as a 3D mesh in a Wavefront OBJ file.

        The x coordinates are in pixels, and the y coordinates and elevations are converted to the same unit with
        the size of a pixel on the ground, so that ``zscale=1`` gives true proportions, even in degrees.

        Args:
            output_path (str | Path): The OBJ file to write.
            clip_zero (bool, optional): Whether to set values below 0 (sea) to 0, by default False.
            zscale (float, optional): Vertical exaggeration: decrease to attenuate the relief, increase to
                accentuate it, by default 1.0.
            solid (bool, optional): Whether to close the surface with walls and a flat base, to make a solid
                object (for 3D printing for example), by default False.
            texture_path (str | Path | None, optional): An image draped over the surface. A ``.mtl`` material file
                is written next to the OBJ file. By default None.

        Raises:
            ValueError: If the raster has no transform, or is smaller than 2 x 2 pixels.

        """
        elevation = self._elevation(clip_zero=False)
        if clip_zero:
            elevation = np.maximum(elevation, 0)  # NaN (missing pixels) are kept
        dx, dy = self._pixel_ground_size()
        write_obj(
            elevation, output_path, z_factor=zscale / dx, y_factor=dy / dx, solid=solid, texture_path=texture_path
        )

    def _mesh(self, *, zscale: float, solid: bool, clip_zero: bool) -> tuple[np.ndarray, np.ndarray]:
        """Return a triangle mesh of the raster, in meters on the ground, with elevations multiplied by zscale."""
        elevation = self._elevation(clip_zero=False)
        if clip_zero:
            elevation = np.maximum(elevation, 0)  # NaN (missing pixels) are kept
        # Pixels are not square on the ground in a geographic CRS: scale x and y separately.
        dx, dy = self._pixel_ground_size()
        vertices, triangles = build_mesh(elevation, z_factor=zscale, solid=solid)
        vertices[:, 0] *= dx
        vertices[:, 1] *= dy
        return vertices, triangles

    def to_stl(
        self,
        path: str | Path,
        *,
        zscale: float = 1.0,
        solid: bool = True,
        width_mm: float | None = None,
        clip_zero: bool = False,
    ) -> None:
        """
        Write the raster as a 3D model in a binary STL file, for 3D printing.

        The model is closed (walls and a flat base) by default, as slicers expect.

        Args:
            path (str | Path): The STL file to write.
            zscale (float, optional): Vertical exaggeration, by default 1 (true proportions).
            solid (bool, optional): Close the surface with walls and a base, by default True.
            width_mm (float | None, optional): Scale the model so that its width (west to east) is this many
                millimeters. By default, one unit is one meter on the ground.
            clip_zero (bool, optional): Set values below 0 (sea) to 0, by default False.

        Raises:
            ValueError: If ``width_mm`` is not positive, or if the raster is not georeferenced or smaller than 2 x 2.

        Examples:
            >>> raster.to_stl("mont_blanc.stl", zscale=1.5, width_mm=150)

        """
        vertices, triangles = self._mesh(zscale=zscale, solid=solid, clip_zero=clip_zero)
        if width_mm is not None:
            if isinstance(width_mm, bool) or not isinstance(width_mm, numbers.Real) or not width_mm > 0:
                msg = f"width_mm must be a positive number, got {width_mm!r}."
                raise ValueError(msg)
            vertices = vertices * (width_mm / np.ptp(vertices[:, 0]))
        vertices[:, 2] -= vertices[:, 2].min()
        write_stl(vertices, triangles, path)

    def to_glb(
        self,
        path: str | Path,
        *,
        zscale: float = 1.0,
        cmap: str | mcolors.Colormap | None = "terrain",
        solid: bool = False,
        clip_zero: bool = False,
    ) -> None:
        """
        Write the raster as a 3D model in a binary glTF file (``.glb``), for the web, Blender or game engines.

        The model is in meters, centered on the origin, with smooth normals and colored with ``cmap``.

        Args:
            path (str | Path): The GLB file to write.
            zscale (float, optional): Vertical exaggeration, by default 1 (true proportions).
            cmap (str | Colormap | None, optional): The colormap of the elevation, by default "terrain". None
                leaves the model white.
            solid (bool, optional): Close the surface with walls and a base, by default False.
            clip_zero (bool, optional): Set values below 0 (sea) to 0, by default False.

        Raises:
            ValueError: If the raster is not georeferenced or smaller than 2 x 2.

        Examples:
            >>> raster.to_glb("mont_blanc.glb", zscale=1.5)

        """
        vertices, triangles = self._mesh(zscale=zscale, solid=solid, clip_zero=clip_zero)
        vertices[:, :2] -= vertices[:, :2].mean(axis=0)
        vertices[:, 2] -= vertices[:, 2].min()
        colors = None
        if cmap is not None:
            elevation = self._elevation(clip_zero=clip_zero).ravel()
            finite = elevation[np.isfinite(elevation)]
            low, high = (float(finite.min()), float(finite.max())) if finite.size else (0.0, 1.0)
            scaled = np.clip((np.nan_to_num(elevation, nan=low) - low) / ((high - low) or 1), 0, 1)
            colors = np.full((len(vertices), 3), 0.6)  # walls and base in gray
            colors[: len(scaled)] = plt.get_cmap(cmap)(scaled)[:, :3]
        write_glb(vertices, triangles, path, colors=colors)

    def to_xarray(self) -> xr.DataArray:
        """
        Convert the raster to an ``xarray.DataArray``, with x and y coordinates and its CRS.

        Missing pixels are NaN. The CRS is stored in a ``spatial_ref`` coordinate, following the CF conventions
        used by rioxarray, so that ``data_array.rio.crs`` works when rioxarray is installed.

        Returns:
            xarray.DataArray: The elevation, with dimensions ``("y", "x")``.

        Raises:
            ImportError: If xarray is not installed (``pip install "elevatr[xarray]"``).

        Examples:
            >>> data_array = raster.to_xarray()
            >>> data_array.sel(x=slice(700_000, 710_000)).plot()

        """
        try:
            import xarray as xr
        except ModuleNotFoundError as e:
            msg = "to_xarray() requires xarray. Install it with: pip install 'elevatr[xarray]'"
            raise ImportError(msg) from e

        if self.transform is None:
            msg = "The raster has no transform: its coordinates are not defined."
            raise ValueError(msg)
        t = self.transform
        x = t.c + t.a * (np.arange(self.width) + 0.5)
        y = t.f + t.e * (np.arange(self.height) + 0.5)
        attrs: dict[str, Any] = {"units": "m", "long_name": "elevation"}
        if self.imagery_sources:
            attrs["imagery_sources"] = self.imagery_sources
        coords: dict[str, Any] = {"y": y, "x": x}
        if self.crs is not None:
            wkt = CRS.from_user_input(self.crs).to_wkt()
            geo_transform = " ".join(str(value) for value in (t.c, t.a, t.b, t.f, t.d, t.e))
            coords["spatial_ref"] = xr.Variable(
                (), 0, attrs={"crs_wkt": wkt, "spatial_ref": wkt, "GeoTransform": geo_transform}
            )
            attrs["grid_mapping"] = "spatial_ref"
        return xr.DataArray(
            self._elevation(clip_zero=False), dims=("y", "x"), coords=coords, attrs=attrs, name="elevation"
        )

    def _prepare_3d(  # pragma: no cover - needs network access
        self,
        *,
        clip_zero: bool,
        zscale: float,
        solid: bool,
        basemap_quality: str | int,
        cache_folder: str | Path | None,
        verbose: bool,
    ) -> tuple[Path, Path, Path]:
        """Download the satellite image and write the textured 3D model, both cached; return them and the folder."""
        check_3d_dependencies()
        folder = resolve_cache_folder(cache_folder).resolve()
        folder.mkdir(parents=True, exist_ok=True)

        raster = self if self.crs is not None and CRS.from_user_input(self.crs) == _WEB_MERCATOR else self.copy()
        raster.reproject(_WEB_MERCATOR)
        bounds = raster.bounds
        if bounds is None:
            msg = "The raster has no transform: it cannot be displayed in 3D."
            raise ValueError(msg)

        basemap_path = folder / f"basemap_{_short_hash(bounds, basemap_quality)}.png"
        if not basemap_path.exists():
            report("Downloading basemap image...", verbose=verbose)
            download_basemap(bounds, basemap_path, zoom=basemap_quality)

        fingerprint = _short_hash(raster.data.tobytes(), raster.data.shape, raster.transform, raster.nodata)
        obj_path = folder / f"raster_{_short_hash(fingerprint, clip_zero, zscale, solid, basemap_path.name)}.obj"
        if not obj_path.exists():
            report("Generating 3D model...", verbose=verbose)
            raster.to_obj(obj_path, clip_zero=clip_zero, zscale=zscale, solid=solid, texture_path=basemap_path)
        return obj_path, basemap_path, folder

    def show_3d(  # pragma: no cover - needs network access and an OpenGL context
        self,
        *,
        clip_zero: bool = False,
        zscale: float = 1.0,
        solid: bool = False,
        basemap_quality: str | int = "auto",
        transparent_background: bool = False,
        render_quality: int = 5,
        phi: float = 30,
        theta: float = 0,
        zoom: float = 1,
        light_intensity: float = 0.5,
        file_path: str | Path | None = None,
        cache_folder: str | Path | None = None,
        show: bool = True,
        interactive: bool = False,
        jupyter_backend: str | None = None,
        verbose: bool = True,
    ) -> Path:
        """
        Render the raster as a 3D model draped with a satellite image.

        Requires the optional dependencies: ``pip install 'elevatr[3d]'``. The raster itself is not modified.

        Args:
            clip_zero (bool, optional): Whether to set values below 0 (sea) to 0, by default False.
            zscale (float, optional): Vertical exaggeration, by default 1.0.
            solid (bool, optional): Whether to add walls and a base below the surface, by default False.
            basemap_quality (str | int, optional): Zoom level of the satellite image, or ``"auto"``. Higher values
                give sharper images. By default "auto".
            transparent_background (bool, optional): Whether the background is transparent, by default False.
            render_quality (int, optional): Scale factor of the rendered image, by default 5.
            phi (float, optional): Elevation angle of the camera, in degrees, by default 30.
            theta (float, optional): Rotation of the camera around the vertical axis, in degrees, by default 0.
            zoom (float, optional): Zoom of the camera, by default 1.
            light_intensity (float, optional): Intensity of the light, by default 0.5.
            file_path (str | Path | None, optional): Copy the rendered image to this file, by default None.
            cache_folder (str | Path | None, optional): Folder for the satellite image, the 3D model and the render,
                by default ``settings.cache_folder``.
            show (bool, optional): Whether to display the rendered image, by default True.
            interactive (bool, optional): Open the model in an interactive view instead of rendering an image: a
                window, or a widget in Jupyter, where the mouse turns and zooms the camera. By default False.
            jupyter_backend (str | None, optional): With ``interactive=True`` in Jupyter, the PyVista backend:
                ``"trame"`` for a fully interactive widget (``pip install 'elevatr[jupyter]'``), ``"html"`` for a
                standalone page, or ``"static"`` for an image. None uses PyVista's default.
            verbose (bool, optional): Whether to print progress messages, by default True.

        Returns:
            Path: The rendered image, in the cache folder; with ``interactive=True``, the 3D model (OBJ file).

        Notes:
            The satellite image, the 3D model and the render are cached, under names derived from the raster data
            and the parameters: rendering the same raster again with other camera settings is fast.

        Examples:
            >>> raster.show_3d(zscale=1.5, phi=35, theta=60)
            >>> raster.show_3d(interactive=True, jupyter_backend="trame")  # in a notebook

        """
        obj_path, basemap_path, folder = self._prepare_3d(
            clip_zero=clip_zero,
            zscale=zscale,
            solid=solid,
            basemap_quality=basemap_quality,
            cache_folder=cache_folder,
            verbose=verbose,
        )
        if interactive:
            show_interactive(
                obj_path,
                basemap_path,
                phi=phi,
                theta=theta,
                zoom=zoom,
                light_intensity=light_intensity,
                jupyter_backend=jupyter_backend,
            )
            return obj_path

        render_params = (phi, theta, zoom, light_intensity, transparent_background, render_quality)
        render_path = folder / f"render_{_short_hash(obj_path.name, *render_params)}.png"
        if not render_path.exists():
            report("Rendering 3D model...", verbose=verbose)
            render_mesh(
                obj_path,
                basemap_path,
                render_path,
                phi=phi,
                theta=theta,
                zoom=zoom,
                light_intensity=light_intensity,
                transparent_background=transparent_background,
                render_quality=render_quality,
            )

        if file_path:
            shutil.copy(render_path, file_path)

        if show:
            fig, ax = plt.subplots(figsize=(10, 10))
            ax.imshow(plt.imread(render_path))
            ax.axis("off")
            fig.tight_layout()
            plt.show()
        return render_path

    def animate_3d(
        self,
        file_path: str | Path,
        *,
        frames: int = 120,
        fps: int = 30,
        size: tuple[int, int] = (1280, 720),
        clip_zero: bool = False,
        zscale: float = 1.0,
        solid: bool = False,
        basemap_quality: str | int = "auto",
        phi: float = 30,
        theta: float = 0,
        zoom: float = 1,
        light_intensity: float = 0.5,
        cache_folder: str | Path | None = None,
        verbose: bool = True,
    ) -> Path:
        """
        Write a video of the camera turning once around the 3D model, draped with a satellite image.

        Requires the optional dependencies ``pip install 'elevatr[3d,video]'``.

        Args:
            file_path (str | Path): The video to write: ``.gif`` or ``.mp4``.
            frames (int, optional): Number of images of the turn, by default 120.
            fps (int, optional): Images per second, by default 30: the default video lasts 4 seconds.
            size (tuple[int, int], optional): Width and height of the video, in pixels, by default (1280, 720).
                MP4 sizes are rounded down to multiples of 16, as video codecs expect.
            clip_zero (bool, optional): Whether to set values below 0 (sea) to 0, by default False.
            zscale (float, optional): Vertical exaggeration, by default 1.0.
            solid (bool, optional): Whether to add walls and a base below the surface, by default False.
            basemap_quality (str | int, optional): Zoom level of the satellite image, or ``"auto"``.
            phi (float, optional): Elevation angle of the camera, in degrees, by default 30.
            theta (float, optional): Azimuth of the camera at the start, in degrees, by default 0.
            zoom (float, optional): Zoom of the camera, by default 1.
            light_intensity (float, optional): Intensity of the light, by default 0.5.
            cache_folder (str | Path | None, optional): Folder for the satellite image and the 3D model, by default
                ``settings.cache_folder``.
            verbose (bool, optional): Whether to print progress messages, by default True.

        Returns:
            Path: The video.

        Raises:
            ValueError: If the file is not a GIF or MP4, or if ``frames``, ``fps`` or ``size`` are not positive.
            ImportError: If the optional dependencies are missing.

        Examples:
            >>> raster.animate_3d("mont_blanc.mp4", zscale=1.5, phi=35)

        """
        file_path = Path(file_path)
        if file_path.suffix.lower() not in VIDEO_SUFFIXES:
            msg = f"The video must be a {' or '.join(VIDEO_SUFFIXES)} file, got {file_path.name!r}."
            raise ValueError(msg)
        for name, value in (("frames", frames), ("fps", fps), ("width", size[0]), ("height", size[1])):
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                msg = f"{name} must be a positive integer, got {value!r}."
                raise ValueError(msg)

        obj_path, basemap_path, _ = self._prepare_3d(  # pragma: no cover - needs network access
            clip_zero=clip_zero,
            zscale=zscale,
            solid=solid,
            basemap_quality=basemap_quality,
            cache_folder=cache_folder,
            verbose=verbose,
        )
        report("Rendering the video...", verbose=verbose)  # pragma: no cover
        animate_mesh(  # pragma: no cover - needs an OpenGL context
            obj_path,
            basemap_path,
            file_path,
            phi=phi,
            theta=theta,
            zoom=zoom,
            light_intensity=light_intensity,
            frames=frames,
            fps=fps,
            window_size=(size[0], size[1]),
        )
        return file_path  # pragma: no cover

    @staticmethod
    def quit(*, cache_folder: str | Path | None = None) -> None:
        """
        Delete the files elevatr stored in the cache folder.

        .. deprecated:: 0.6.0
            Use :func:`elevatr.clear_cache` instead.

        Args:
            cache_folder (str | Path | None, optional): The cache folder, by default ``settings.cache_folder``.

        """
        warnings.warn(
            "Raster.quit() is deprecated and will be removed in a future version: use elevatr.clear_cache().",
            DeprecationWarning,
            stacklevel=2,
        )
        clear_cache(cache_folder)
