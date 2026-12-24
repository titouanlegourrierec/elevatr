# Copyright (c) 2025 Titouan Le Gourrierec
"""Elevation profiles along lines and GPX tracks."""

from __future__ import annotations

import math
import numbers
from itertools import pairwise
from typing import TYPE_CHECKING, Any

import matplotlib.pyplot as plt
import numpy as np
from pyproj import Geod

from ._core import AWS, _resolve_zoom, validate_source
from ._geometry import parse_lines
from ._points import get_elev_points
from ._tiles import ground_resolution


if TYPE_CHECKING:
    from pathlib import Path

    from matplotlib.axes import Axes


_GEOD = Geod(ellps="WGS84")
_COPERNICUS_STEP = {"copernicus": 30.0, "copernicus-90": 90.0}


class Profile:
    """
    An elevation profile: points along a line, with their distance from the start and their elevation.

    Attributes:
        lon (np.ndarray): Longitudes of the points, in degrees.
        lat (np.ndarray): Latitudes of the points, in degrees.
        distance (np.ndarray): Distance of each point from the start, along the line, in meters.
        elevation (np.ndarray): Elevation of each point, in meters (NaN where there is no data).

    """

    def __init__(self, lon: np.ndarray, lat: np.ndarray, distance: np.ndarray, elevation: np.ndarray) -> None:
        """Create a profile from arrays of the same length."""
        arrays = [np.asarray(values, dtype=np.float64) for values in (lon, lat, distance, elevation)]
        if len({len(values) for values in arrays}) != 1:
            msg = "lon, lat, distance and elevation must have the same length."
            raise ValueError(msg)
        self.lon, self.lat, self.distance, self.elevation = arrays

    def __len__(self) -> int:
        """Return the number of points."""
        return len(self.distance)

    def __repr__(self) -> str:
        """Return a short description of the profile."""
        return (
            f"Profile(points={len(self)}, length={self.length / 1000:.2f} km, ascent={self.ascent:.0f} m, "
            f"descent={self.descent:.0f} m, elevation={self.min_elevation:.0f}-{self.max_elevation:.0f} m)"
        )

    @property
    def length(self) -> float:
        """The length of the line, in meters."""
        return float(self.distance[-1]) if len(self) else 0.0

    @property
    def ascent(self) -> float:
        """The total elevation gain, in meters."""
        steps = np.diff(self.elevation)
        return float(np.nansum(steps[steps > 0]))

    @property
    def descent(self) -> float:
        """The total elevation loss, in meters, as a positive number."""
        steps = np.diff(self.elevation)
        return float(-np.nansum(steps[steps < 0]))

    @property
    def min_elevation(self) -> float:
        """The lowest elevation, in meters."""
        return float(np.nanmin(self.elevation)) if np.isfinite(self.elevation).any() else math.nan

    @property
    def max_elevation(self) -> float:
        """The highest elevation, in meters."""
        return float(np.nanmax(self.elevation)) if np.isfinite(self.elevation).any() else math.nan

    def to_dict(self) -> dict[str, np.ndarray]:
        """
        Return the columns of the profile.

        Returns:
            dict[str, np.ndarray]: ``distance``, ``lon``, ``lat`` and ``elevation``, for example to build a pandas
                DataFrame: ``pd.DataFrame(profile.to_dict())``.

        """
        return {"distance": self.distance, "lon": self.lon, "lat": self.lat, "elevation": self.elevation}

    def to_csv(self, path: str | Path) -> None:
        """
        Write the profile to a CSV file, with columns ``distance_m``, ``lon``, ``lat`` and ``elevation_m``.

        Args:
            path (str | Path): The file to write.

        """
        columns = np.column_stack([self.distance, self.lon, self.lat, self.elevation])
        np.savetxt(path, columns, delimiter=",", header="distance_m,lon,lat,elevation_m", comments="", fmt="%.7f")

    def plot(self, ax: Axes | None = None, *, color: str = "tab:brown", fill: bool = True, **kwargs: Any) -> Axes:  # noqa: ANN401
        """
        Plot the elevation against the distance.

        Args:
            ax (Axes | None, optional): The axes to draw on, by default a new figure.
            color (str, optional): The color of the line, by default "tab:brown".
            fill (bool, optional): Fill the area under the line, by default True.
            **kwargs: Passed to ``ax.plot``.

        Returns:
            Axes: The axes.

        """
        if ax is None:
            _, ax = plt.subplots(figsize=(10, 4))
        km = self.distance / 1000
        ax.plot(km, self.elevation, color=color, **kwargs)
        if fill and np.isfinite(self.elevation).any():
            ax.fill_between(km, self.elevation, np.nanmin(self.elevation), color=color, alpha=0.2)
        ax.set_xlabel("Distance (km)")
        ax.set_ylabel("Elevation (m)")
        ax.set_xlim(0, km[-1] if len(km) and km[-1] > 0 else 1)
        ax.grid(visible=True, alpha=0.3)
        return ax


def densify(parts: list[np.ndarray], step: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Add points along lines, at most ``step`` meters apart, following great circles.

    Lines are joined end to end: the distance from the end of a line to the start of the next one is counted.

    Args:
        parts (list[np.ndarray]): The ``(lon, lat)`` vertices of each line.
        step (float): The largest distance between two points, in meters.

    Returns:
        tuple[np.ndarray, np.ndarray, np.ndarray]: Longitudes, latitudes, and distances from the start in meters.

    """
    vertices = np.concatenate(parts)
    lons, lats = [vertices[0, 0]], [vertices[0, 1]]
    distances = [0.0]
    for (lon0, lat0), (lon1, lat1) in pairwise(vertices):
        length = _GEOD.inv(lon0, lat0, lon1, lat1)[2]
        count = max(1, math.ceil(length / step))
        if count > 1:
            inner = np.array(_GEOD.npts(lon0, lat0, lon1, lat1, count - 1)).reshape(-1, 2)
            lons.extend(inner[:, 0])
            lats.extend(inner[:, 1])
        lons.append(lon1)
        lats.append(lat1)
        distances.extend(distances[-1] + length * np.arange(1, count + 1) / count)
    return np.array(lons), np.array(lats), np.array(distances)


def get_elev_profile(
    line: object,
    zoom: int | None = None,
    *,
    resolution: float | None = None,
    source: str = "aws",
    step: float | None = None,
    method: str = "bilinear",
    cache_folder: str | Path | None = None,
    use_cache: bool = True,
    delete_cache: bool = True,
    verbose: bool = True,
) -> Profile:
    """
    Get the elevation profile along a line or a GPX track.

    Points are added along the line, following great circles, so that they are at most ``step`` meters apart; only
    the tiles they cross are read.

    Args:
        line (object): The line, in WGS84 (EPSG:4326): a path to a GPX file (its tracks and routes), a sequence of
            ``(lon, lat)`` vertices, an array of shape ``(n, 2)``, or a LineString or MultiLineString geometry
            (GeoJSON dictionary, shapely geometry, GeoDataFrame...). Several lines are joined end to end.
        zoom (int | None, optional): Zoom level of the AWS Terrain Tiles. By default, if ``resolution`` is not given
            either, 14: the finest.
        resolution (float | None, optional): The wanted size of a pixel on the ground, in meters, instead of a
            zoom level.
        source (str, optional): ``"aws"``, ``"copernicus"`` or ``"copernicus-90"``, by default "aws".
        step (float | None, optional): The largest distance between two points of the profile, in meters. By
            default, the size of a pixel of the data.
        method (str, optional): ``"bilinear"`` or ``"nearest"``, see :func:`get_elev_points`.
        cache_folder (str | Path | None, optional): Folder for the downloaded AWS tiles.
        use_cache (bool, optional): Reuse the tiles already in the cache folder, by default True.
        delete_cache (bool, optional): Delete the tiles downloaded by this call at the end, by default True.
        verbose (bool, optional): Show a progress bar and progress messages, by default True.

    Returns:
        Profile: The profile, with its length, ascent and descent, which can be plotted or saved to CSV.

    Raises:
        TypeError: If an argument has the wrong type.
        ValueError: If an argument has an invalid value.
        DownloadError: If a tile cannot be downloaded.

    Examples:
        >>> import elevatr as elv
        >>> profile = elv.get_elev_profile("hike.gpx")
        >>> profile.length, profile.ascent, profile.descent
        >>> profile.plot()

    """
    parts = parse_lines(line)
    source = validate_source(source)
    if step is not None and (isinstance(step, bool) or not isinstance(step, numbers.Real) or not step > 0):
        msg = f"step must be a positive number of meters, got {step!r}."
        raise ValueError(msg)
    if source == AWS and zoom is None and resolution is None:
        zoom = 14
    vertices = np.concatenate(parts)
    bbox = (
        float(vertices[:, 0].min()),
        float(vertices[:, 1].min()),
        float(vertices[:, 0].max()),
        float(vertices[:, 1].max()),
    )
    level = _resolve_zoom(zoom, resolution, bbox, source=source, verbose=False)
    if step is None:
        latitude = float(np.mean(vertices[:, 1]))
        step = _COPERNICUS_STEP[source] if level is None else ground_resolution(level, latitude)

    lon, lat, distance = densify(parts, float(step))
    elevation = get_elev_points(
        np.column_stack([lon, lat]),
        level,
        source=source,
        method=method,
        cache_folder=cache_folder,
        use_cache=use_cache,
        delete_cache=delete_cache,
        verbose=verbose,
    )
    return Profile(lon, lat, distance, elevation)
