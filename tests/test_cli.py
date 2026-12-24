# Copyright (c) 2025 Titouan Le Gourrierec
"""Tests of the command line interface, with synthetic tiles."""

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import rasterio

import elevatr as elv
from elevatr import settings
from elevatr.cli import build_parser, main


BBOX = ["-3.3", "54.4", "-2.9", "54.6"]  # negative longitudes must be read as numbers, not options


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    """--version prints the version of the package."""
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"elevatr {elv.__version__}"


def test_a_command_is_required(capsys: pytest.CaptureFixture[str]) -> None:
    """Without a command, the usage is printed with exit code 2."""
    with pytest.raises(SystemExit) as exit_info:
        main([])
    assert exit_info.value.code == 2
    assert "COMMAND" in capsys.readouterr().err


def test_negative_coordinates_are_parsed() -> None:
    """Negative values are numbers, in --bbox and in point coordinates."""
    parser = build_parser()
    args = parser.parse_args(["raster", "--bbox", *BBOX, "-z", "5", "-o", "out.tif"])
    assert args.bbox == [-3.3, 54.4, -2.9, 54.6]
    args = parser.parse_args(["point", "-70.01", "-32.65", "-z", "10"])
    assert args.coordinates == [-70.01, -32.65]
    assert args.zoom == 10


def test_zoom_and_resolution_are_exclusive(capsys: pytest.CaptureFixture[str]) -> None:
    """--zoom and --resolution cannot be given together."""
    with pytest.raises(SystemExit):
        main(["raster", "-b", *BBOX, "-z", "5", "-r", "30", "-o", "out.tif"])
    assert "not allowed with" in capsys.readouterr().err


def test_raster_to_geotiff(tmp_path: Path, fake_download: list[str]) -> None:
    """The raster command writes a (Cloud Optimized) GeoTIFF and keeps no tile by default."""
    output = tmp_path / "out.tif"
    code = main(["raster", "-b", *BBOX, "-z", "5", "-o", str(output), "--cog", "-q", "--cache-folder", str(tmp_path)])
    assert code == 0
    assert len(fake_download) == 1
    with rasterio.open(output) as src:
        assert src.tags(ns="IMAGE_STRUCTURE")["LAYOUT"] == "COG"
        assert src.crs == "EPSG:3857"
    assert not list(tmp_path.glob("geotiff_*"))


@pytest.mark.parametrize(
    ("suffix", "extra"),
    [(".png", ["--product", "slope"]), (".obj", ["--solid"]), (".stl", ["--width-mm", "100"]), (".glb", [])],
)
def test_raster_formats(tmp_path: Path, fake_download: list[str], suffix: str, extra: list[str]) -> None:  # noqa: ARG001
    """Images and 3D models are written according to the suffix of the output."""
    output = tmp_path / f"out{suffix}"
    assert main(["raster", "-b", *BBOX, "-z", "6", "-o", str(output), "-q", *extra]) == 0
    assert output.stat().st_size > 0


def test_raster_product(tmp_path: Path, fake_download: list[str]) -> None:  # noqa: ARG001
    """--product writes a terrain derivative."""
    output = tmp_path / "hillshade.tif"
    assert main(["raster", "-b", *BBOX, "-z", "6", "-o", str(output), "--product", "hillshade", "-q"]) == 0
    with rasterio.open(output) as src:
        data = src.read(1)
    assert np.nanmax(data) <= 255


def test_raster_from_a_geojson_file(tmp_path: Path, fake_download: list[str]) -> None:  # noqa: ARG001
    """--area reads the area from a GeoJSON file."""
    area = tmp_path / "area.geojson"
    polygon = [[-10, 50], [5, 50], [5, 58], [-10, 50]]  # large enough to cover the big pixels of synthetic tiles
    area.write_text(json.dumps({"type": "Polygon", "coordinates": [polygon]}))
    output = tmp_path / "out.tif"
    assert main(["raster", "-a", str(area), "-z", "6", "--clip", "geometry", "-o", str(output), "-q"]) == 0
    with rasterio.open(output) as src:
        assert src.nodata is not None


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["-o", "out.xyz"], "Unknown output format"),
        (["-o", "out.stl", "--product", "slope"], "3D models show the elevation"),
    ],
)
def test_raster_errors(
    capsys: pytest.CaptureFixture[str], fake_download: list[str], arguments: list[str], message: str
) -> None:
    """Invalid outputs are reported before downloading, with exit code 1."""
    assert main(["raster", "-b", *BBOX, "-z", "5", *arguments]) == 1
    assert message in capsys.readouterr().err
    assert not fake_download


def test_missing_geojson_file(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    """A missing area file is reported."""
    assert main(["raster", "-a", str(tmp_path / "missing.geojson"), "-z", "5", "-o", "out.tif"]) == 1
    assert "Cannot read the GeoJSON file" in capsys.readouterr().err


def test_point(capsys: pytest.CaptureFixture[str], fake_download: list[str]) -> None:  # noqa: ARG001
    """The point command prints a CSV table."""
    assert main(["point", "-3.1", "54.5", "-3.0", "54.45", "-z", "6", "-q"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "lon,lat,elevation"
    assert len(lines) == 3
    lon, lat, elevation = lines[1].split(",")
    assert (float(lon), float(lat)) == (-3.1, 54.5)
    assert float(elevation) == pytest.approx(elv.get_elev_points((-3.1, 54.5), 6, verbose=False)[0], abs=0.01)


def test_point_needs_pairs(capsys: pytest.CaptureFixture[str]) -> None:
    """An odd number of coordinates is an error."""
    assert main(["point", "1", "2", "3"]) == 1
    assert "pairs" in capsys.readouterr().err


def test_profile(capsys: pytest.CaptureFixture[str], tmp_path: Path, fake_download: list[str]) -> None:  # noqa: ARG001
    """The profile command prints a summary and writes the points."""
    output = tmp_path / "profile.csv"
    code = main(["profile", "--line", "-3.2", "54.45", "-3.0", "54.55", "-z", "6", "-o", str(output), "-q"])
    assert code == 0
    summary = capsys.readouterr().out
    assert "length:" in summary
    assert "ascent:" in summary
    assert output.read_text().startswith("distance")


def test_profile_from_files(tmp_path: Path, fake_download: list[str]) -> None:  # noqa: ARG001
    """A GPX or GeoJSON file is read, and an image is written for other suffixes."""
    gpx = tmp_path / "track.gpx"
    gpx.write_text(
        '<gpx xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>'
        '<trkpt lat="54.45" lon="-3.2"/><trkpt lat="54.55" lon="-3.0"/>'
        "</trkseg></trk></gpx>"
    )
    line = tmp_path / "line.geojson"
    line.write_text(json.dumps({"type": "LineString", "coordinates": [[-3.2, 54.45], [-3.0, 54.55]]}))
    for track in (gpx, line):
        output = tmp_path / f"{track.stem}.png"
        assert main(["profile", str(track), "-z", "6", "-o", str(output), "-q"]) == 0
        assert output.stat().st_size > 0


def test_contours(tmp_path: Path, fake_download: list[str]) -> None:  # noqa: ARG001
    """The contours command writes a GeoJSON file."""
    output = tmp_path / "contours.geojson"
    assert main(["contours", "-b", *BBOX, "-z", "6", "--levels", "100", "200", "-o", str(output), "-q"]) == 0
    collection = json.loads(output.read_text())
    assert collection["type"] == "FeatureCollection"


def test_yes_skips_the_confirmation_only_during_the_command(fake_download: list[str], tmp_path: Path) -> None:  # noqa: ARG001
    """--yes answers the confirmation of large downloads, and the setting is restored afterwards."""
    settings.min_size_for_confirmation = 0
    output = tmp_path / "out.tif"
    assert main(["raster", "-b", *BBOX, "-z", "5", "-o", str(output), "-q"]) == 1  # not interactive: cancelled
    assert main(["raster", "-b", *BBOX, "-z", "5", "-o", str(output), "-q", "--yes"]) == 0
    assert settings.ask_confirmation is True


def test_clear_cache(tmp_path: Path) -> None:
    """clear-cache deletes the files of elevatr only."""
    (tmp_path / "geotiff_1_2_3.tif").write_bytes(b"")
    (tmp_path / "notes.txt").write_text("keep me")
    assert main(["clear-cache", "--cache-folder", str(tmp_path)]) == 0
    assert [path.name for path in tmp_path.iterdir()] == ["notes.txt"]


def test_python_m_elevatr() -> None:
    """Python -m elevatr runs the command line interface."""
    result = subprocess.run([sys.executable, "-m", "elevatr", "--version"], capture_output=True, text=True, check=True)
    assert result.stdout.strip() == f"elevatr {elv.__version__}"
