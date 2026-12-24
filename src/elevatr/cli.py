# Copyright (c) 2025 Titouan Le Gourrierec
"""
Command line interface: ``elevatr`` (or ``python -m elevatr``).

Examples::

    elevatr raster --bbox 6.75 45.75 7.0 45.95 --resolution 30 -o mont_blanc.tif --cog
    elevatr point 6.8652 45.8326 86.925 27.9881
    elevatr profile track.gpx -o profile.csv
    elevatr contours --bbox 6.75 45.75 7.0 45.95 --zoom 12 --interval 100 -o contours.geojson

"""

import argparse
import csv
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import __version__, settings
from ._cache import clear_cache
from ._core import VALID_CLIPS, VALID_SOURCES, get_elev_raster
from ._points import get_elev_points
from ._profile import get_elev_profile
from .exceptions import ElevatrError


RASTER_FORMATS = (".tif", ".tiff", ".png", ".obj", ".stl", ".glb")
TERRAIN_PRODUCTS = ("elevation", "slope", "aspect", "hillshade")


# ------------------------------------------------------------------ arguments


def _area(args: argparse.Namespace) -> object:
    """Return the area of interest: the bounding box, or the geometry read from a GeoJSON file."""
    if args.bbox is not None:
        return tuple(args.bbox)
    return _read_geojson(args.area)


def _read_geojson(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        msg = f"Cannot read the GeoJSON file {path}: {e}"
        raise ValueError(msg) from e


def _source_options(args: argparse.Namespace) -> dict[str, Any]:
    """Return the options shared by the downloading functions."""
    return {
        "zoom": args.zoom,
        "resolution": args.resolution,
        "source": args.source,
        "cache_folder": args.cache_folder,
        "delete_cache": not args.keep_cache,
        "verbose": not args.quiet,
    }


def _add_source_arguments(parser: argparse.ArgumentParser, *, default_zoom: str = "") -> None:
    group = parser.add_argument_group("data")
    precision = group.add_mutually_exclusive_group()
    precision.add_argument("-z", "--zoom", type=int, help=f"zoom level, from 0 to 14{default_zoom}")
    precision.add_argument(
        "-r", "--resolution", type=float, metavar="METERS", help="size of a pixel on the ground, instead of --zoom"
    )
    group.add_argument("-s", "--source", default="aws", choices=VALID_SOURCES, help="data source (default: aws)")


def _add_area_arguments(parser: argparse.ArgumentParser) -> None:
    area = parser.add_argument_group("area").add_mutually_exclusive_group(required=True)
    area.add_argument(
        "-b",
        "--bbox",
        nargs=4,
        type=float,
        metavar=("MIN_LON", "MIN_LAT", "MAX_LON", "MAX_LAT"),
        help="bounding box in degrees; min_lon > max_lon crosses the antimeridian",
    )
    area.add_argument("-a", "--area", type=Path, metavar="GEOJSON", help="GeoJSON file of the area")


def _common_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    group = common.add_argument_group("general")
    group.add_argument("-q", "--quiet", action="store_true", help="print no progress messages")
    group.add_argument("-y", "--yes", action="store_true", help="download without asking, even large areas")
    group.add_argument("--cache-folder", type=Path, metavar="FOLDER", help="where tiles are stored")
    group.add_argument("--keep-cache", action="store_true", help="keep the downloaded tiles for next time")
    return common


def build_parser() -> argparse.ArgumentParser:
    """
    Build the parser of the ``elevatr`` command.

    Returns:
        argparse.ArgumentParser: The parser, with one subcommand per task.

    """
    parser = argparse.ArgumentParser(
        prog="elevatr",
        description="Download elevation data: rasters, points, profiles and contour lines.",
        epilog="Run 'elevatr COMMAND --help' for the options of a command.",
    )
    parser.add_argument("-V", "--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    common = _common_parser()

    raster = commands.add_parser(
        "raster",
        parents=[common],
        help="download an elevation raster and write it to a file",
        description="Download an elevation raster and write it to a file: GeoTIFF (.tif), image (.png), "
        "or 3D model (.obj, .stl, .glb).",
    )
    _add_area_arguments(raster)
    _add_source_arguments(raster)
    raster.add_argument("-o", "--output", type=Path, required=True, help=f"output file: {', '.join(RASTER_FORMATS)}")
    raster.add_argument("--crs", help="CRS of the raster, such as EPSG:3857 (default: native CRS of the source)")
    raster.add_argument("--clip", default="bbox", choices=VALID_CLIPS, help="how to crop the tiles (default: bbox)")
    raster.add_argument(
        "--product", default="elevation", choices=TERRAIN_PRODUCTS, help="what to write (default: elevation)"
    )
    tif = raster.add_argument_group("GeoTIFF")
    tif.add_argument("--compress", choices=["lzw", "packbits", "deflate", "zstd", "lzma"], help="compression")
    tif.add_argument("--cog", action="store_true", help="write a Cloud Optimized GeoTIFF")
    model = raster.add_argument_group("3D models")
    model.add_argument("--zscale", type=float, default=1.0, help="vertical exaggeration (default: 1)")
    model.add_argument("--solid", action="store_true", help="add walls and a base (always on for .stl)")
    model.add_argument("--width-mm", type=float, help="width of the STL model in millimeters")
    raster.set_defaults(handler=_run_raster)

    point = commands.add_parser(
        "point",
        parents=[common],
        help="print the elevation of points",
        description="Print the elevation of points as CSV (lon,lat,elevation). Missing values are empty.",
    )
    point.add_argument("coordinates", nargs="+", type=float, metavar="LON LAT", help="longitude and latitude pairs")
    _add_source_arguments(point, default_zoom=" (default: 14)")
    point.add_argument("--method", default="bilinear", choices=["bilinear", "nearest"], help="interpolation")
    point.set_defaults(handler=_run_point)

    profile = commands.add_parser(
        "profile",
        parents=[common],
        help="compute the elevation profile of a line or a GPX track",
        description="Compute the elevation profile of a line or a GPX track: print its summary, and write the "
        "points to a CSV file or a plot to an image.",
    )
    line = profile.add_mutually_exclusive_group(required=True)
    line.add_argument("track", nargs="?", type=Path, help="GPX or GeoJSON file of the line")
    line.add_argument("--line", nargs="+", type=float, metavar="LON LAT", help="vertices, instead of a file")
    _add_source_arguments(profile, default_zoom=" (default: pixel size of the data)")
    profile.add_argument("--step", type=float, metavar="METERS", help="distance between the points")
    profile.add_argument("-o", "--output", type=Path, help="CSV file of the points, or image (.png, .svg, .pdf)")
    profile.set_defaults(handler=_run_profile)

    contours = commands.add_parser(
        "contours",
        parents=[common],
        help="trace contour lines and write them as GeoJSON",
        description="Trace contour lines and write them to a GeoJSON file, in WGS84.",
    )
    _add_area_arguments(contours)
    _add_source_arguments(contours)
    levels = contours.add_mutually_exclusive_group()
    levels.add_argument("-i", "--interval", type=float, metavar="METERS", help="spacing of the lines")
    levels.add_argument("--levels", nargs="+", type=float, metavar="METERS", help="elevations of the lines")
    contours.add_argument("-o", "--output", type=Path, required=True, help="GeoJSON file")
    contours.set_defaults(handler=_run_contours)

    cache = commands.add_parser(
        "clear-cache", help="delete the downloaded files", description="Delete the files elevatr stored."
    )
    cache.add_argument("--cache-folder", type=Path, metavar="FOLDER", help="cache folder (default: user cache)")
    cache.set_defaults(handler=_run_clear_cache)
    return parser


def _pairs(values: Sequence[float], option: str) -> list[tuple[float, float]]:
    if len(values) % 2:
        msg = f"{option} needs pairs of longitude and latitude, got {len(values)} numbers."
        raise ValueError(msg)
    return list(zip(values[::2], values[1::2], strict=True))


# ------------------------------------------------------------------ commands


def _run_raster(args: argparse.Namespace) -> None:
    suffix = args.output.suffix.lower()
    if suffix not in RASTER_FORMATS:
        msg = f"Unknown output format {suffix or args.output.name!r}: use {', '.join(RASTER_FORMATS)}."
        raise ValueError(msg)
    if args.product != "elevation" and suffix in (".obj", ".stl", ".glb"):
        msg = "3D models show the elevation: use --product elevation."
        raise ValueError(msg)

    raster = get_elev_raster(_area(args), crs=args.crs, clip=args.clip, **_source_options(args))
    product = {
        "elevation": lambda: raster,
        "slope": raster.slope,
        "aspect": raster.aspect,
        "hillshade": raster.hillshade,
    }[args.product]()

    if suffix in (".tif", ".tiff"):
        product.to_tif(args.output, compress=args.compress, cog=args.cog)
    elif suffix == ".png":
        _save_map(product, args.output, args.product)
    elif suffix == ".obj":
        raster.to_obj(args.output, zscale=args.zscale, solid=args.solid)
    elif suffix == ".stl":
        raster.to_stl(args.output, zscale=args.zscale, width_mm=args.width_mm)
    else:
        raster.to_glb(args.output, zscale=args.zscale, solid=args.solid)
    _done(args, f"Wrote {args.output} ({raster.height} x {raster.width} pixels).")


def _save_map(raster: Any, path: Path, product: str) -> None:  # noqa: ANN401
    import matplotlib.pyplot as plt

    cmap = {"elevation": "terrain", "slope": "magma", "aspect": "twilight", "hillshade": "gray"}[product]
    fig, ax = plt.subplots(figsize=(10, 8))
    try:
        raster.show(cmap=cmap, ax=ax, hillshade=product == "elevation")
        fig.savefig(path, dpi=150, bbox_inches="tight")
    finally:
        plt.close(fig)


def _run_point(args: argparse.Namespace) -> None:
    points = _pairs(args.coordinates, "point")
    elevations = get_elev_points(points, method=args.method, **_source_options(args))
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["lon", "lat", "elevation"])
    for (lon, lat), elevation in zip(points, elevations, strict=True):
        writer.writerow([lon, lat, "" if elevation != elevation else round(float(elevation), 2)])  # noqa: PLR0124


def _run_profile(args: argparse.Namespace) -> None:
    if args.line is not None:
        line: object = _pairs(args.line, "--line")
    elif args.track.suffix.lower() == ".gpx":
        line = args.track
    else:
        line = _read_geojson(args.track)
    profile = get_elev_profile(line, step=args.step, **_source_options(args))
    print(  # noqa: T201
        f"points: {len(profile)}\n"
        f"length: {profile.length / 1000:.2f} km\n"
        f"ascent: {profile.ascent:.0f} m\n"
        f"descent: {profile.descent:.0f} m\n"
        f"min elevation: {profile.min_elevation:.0f} m\n"
        f"max elevation: {profile.max_elevation:.0f} m"
    )
    if args.output is None:
        return
    if args.output.suffix.lower() == ".csv":
        profile.to_csv(args.output)
    else:
        import matplotlib.pyplot as plt

        fig, ax = plt.subplots(figsize=(10, 4))
        try:
            profile.plot(ax=ax)
            fig.savefig(args.output, dpi=150, bbox_inches="tight")
        finally:
            plt.close(fig)
    _done(args, f"Wrote {args.output}.")


def _run_contours(args: argparse.Namespace) -> None:
    raster = get_elev_raster(_area(args), **_source_options(args))
    collection = raster.contours(args.interval, levels=args.levels, file_path=args.output)
    _done(args, f"Wrote {args.output} ({len(collection['features'])} levels).")


def _run_clear_cache(args: argparse.Namespace) -> None:
    clear_cache(args.cache_folder)


def _done(args: argparse.Namespace, message: str) -> None:
    if not args.quiet:
        print(message, file=sys.stderr)  # noqa: T201


# ------------------------------------------------------------------ entry point


def main(argv: Sequence[str] | None = None) -> int:
    """
    Run the ``elevatr`` command.

    Args:
        argv (Sequence[str] | None, optional): The arguments, by default those of the command line.

    Returns:
        int: The exit code: 0 on success, 1 on error, 2 on invalid arguments, 130 if interrupted.

    """
    parser = build_parser()
    args = parser.parse_args(argv)
    ask_confirmation = settings.ask_confirmation
    if getattr(args, "yes", False):
        settings.ask_confirmation = False
    try:
        args.handler(args)
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)  # noqa: T201
        return 130
    except (ElevatrError, ValueError, TypeError, ImportError, OSError) as e:
        print(f"elevatr: error: {e}", file=sys.stderr)  # noqa: T201
        return 1
    finally:
        settings.ask_confirmation = ask_confirmation
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
