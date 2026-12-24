# Copyright (c) 2025 Titouan Le Gourrierec
"""Tests of elevation profiles."""

from collections.abc import Callable
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pytest
from pyproj import Geod

import elevatr as elv
from elevatr import Profile
from elevatr._profile import densify


GEOD = Geod(ellps="WGS84")
GPX = """<?xml version="1.0"?>
<gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1">
  <trk><trkseg>
    <trkpt lat="45.1" lon="6.1"/><trkpt lat="45.1" lon="6.3"/>
  </trkseg></trk>
</gpx>
"""


def _profile(elevation: list[float]) -> Profile:
    n = len(elevation)
    return Profile(np.zeros(n), np.zeros(n), np.arange(n) * 100.0, np.array(elevation))


def test_statistics() -> None:
    """Length, ascent, descent and extremes; NaN values are skipped."""
    profile = _profile([100, 150, 120, np.nan, 200, 180])
    assert len(profile) == 6
    assert profile.length == 500
    assert profile.ascent == 50
    assert profile.descent == 50
    assert (profile.min_elevation, profile.max_elevation) == (100, 200)
    assert "length=0.50 km" in repr(profile)


def test_statistics_without_data() -> None:
    """A profile without data has no extremes."""
    profile = _profile([np.nan, np.nan])
    assert np.isnan(profile.min_elevation)
    assert np.isnan(profile.max_elevation)
    assert profile.ascent == 0


def test_arrays_must_have_the_same_length() -> None:
    """Mismatched arrays are an error."""
    with pytest.raises(ValueError, match="same length"):
        Profile(np.zeros(2), np.zeros(2), np.zeros(3), np.zeros(2))


def test_to_dict_and_csv(tmp_path: Path) -> None:
    """The columns can be exported."""
    profile = _profile([100, 150])
    assert list(profile.to_dict()) == ["distance", "lon", "lat", "elevation"]
    path = tmp_path / "profile.csv"
    profile.to_csv(path)
    lines = path.read_text().splitlines()
    assert lines[0] == "distance_m,lon,lat,elevation_m"
    np.testing.assert_allclose(np.loadtxt(path, delimiter=",", skiprows=1)[1], [100, 0, 0, 150])


def test_plot() -> None:
    """The profile is plotted in km and m, on new or given axes."""
    profile = _profile([100, 150, 120])
    ax = profile.plot()
    assert ax.get_xlabel() == "Distance (km)"
    assert ax.get_xlim() == (0, pytest.approx(0.2))
    _, other = plt.subplots()
    assert profile.plot(ax=other, fill=False) is other
    assert len(other.collections) == 0
    plt.close("all")


def test_densify_follows_the_geodesic() -> None:
    """Points are at most step apart, and distances are geodesic."""
    lon, lat, distance = densify([np.array([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0]])], 10_000)
    assert len(lon) == len(lat) == len(distance)
    total = GEOD.inv(0, 0, 1, 0)[2] + GEOD.inv(1, 0, 1, 1)[2]
    assert distance[-1] == pytest.approx(total)
    assert np.diff(distance).max() <= 10_000
    assert (lon[0], lat[0], lon[-1], lat[-1]) == (0, 0, 1, 1)
    assert 1.0 in lon  # the vertex in the middle is kept


def test_densify_joins_lines() -> None:
    """Lines are joined end to end; a step longer than a segment keeps the vertices only."""
    lon, _, distance = densify([np.array([[0.0, 0.0], [0.1, 0.0]]), np.array([[0.2, 0.0], [0.3, 0.0]])], 1e9)
    np.testing.assert_allclose(lon, [0, 0.1, 0.2, 0.3])
    assert distance[-1] == pytest.approx(GEOD.inv(0, 0, 0.3, 0)[2])


def test_profile_from_a_gpx_file(tmp_path: Path, fake_copernicus: Callable[..., Path]) -> None:
    """A GPX track is read, densified at the resolution of the data, and sampled."""
    fake_copernicus(6, 45)
    path = tmp_path / "track.gpx"
    path.write_text(GPX)
    profile = elv.get_elev_profile(path, source="copernicus", verbose=False)
    assert profile.length == pytest.approx(GEOD.inv(6.1, 45.1, 6.3, 45.1)[2])
    assert np.diff(profile.distance).max() <= 30
    assert not np.isnan(profile.elevation).any()


def test_profile_with_the_aws_tiles(fake_download: list[str]) -> None:
    """With the AWS tiles, zoom 14 is the default, and the step is the size of a pixel."""
    profile = elv.get_elev_profile([(6.86, 45.83), (6.861, 45.83)], verbose=False)
    assert all("/geotiff/14/" in url for url in fake_download)
    assert np.diff(profile.distance).max() <= 4.78 * np.cos(np.radians(45.83)) + 1e-6


def test_custom_step_and_zoom(fake_download: list[str]) -> None:
    """Step and zoom can be given."""
    profile = elv.get_elev_profile([(6.86, 45.83), (6.87, 45.83)], 8, step=100, verbose=False)
    assert all("/geotiff/8/" in url for url in fake_download)
    assert len(profile) == 9


@pytest.mark.parametrize(("step", "match"), [(-1, "step must be"), (True, "step must be"), ("10", "step must be")])
def test_invalid_step(step: object, match: str) -> None:
    """Step must be a positive number."""
    with pytest.raises(ValueError, match=match):
        elv.get_elev_profile([(6.86, 45.83), (6.87, 45.83)], step=step, verbose=False)  # ty: ignore[invalid-argument-type]


@pytest.mark.network
def test_real_profile() -> None:
    """From Chamonix to the summit of Mont Blanc: about 3700 m of ascent."""
    profile = elv.get_elev_profile([(6.8694, 45.9237), (6.8652, 45.8326)], resolution=100, verbose=False)
    assert 3600 < profile.ascent < 3900
