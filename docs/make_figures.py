# Copyright (c) 2025 Titouan Le Gourrierec
"""
Generate the figures of the examples page, with real data.

Usage::

    uv run python docs/make_figures.py            # every figure
    uv run python docs/make_figures.py clip_geometry profile
"""

import math
import sys
from collections.abc import Callable
from pathlib import Path

import matplotlib as mpl


mpl.use("Agg")

import matplotlib.pyplot as plt

import elevatr as elv


OUTPUT = Path(__file__).parent / "source" / "_static" / "examples"
FIGURES: dict[str, Callable[[], None]] = {}

ETNA = {
    "type": "Polygon",
    "coordinates": [
        [(14.995 + 0.19 * math.cos(t * math.pi / 32), 37.751 + 0.15 * math.sin(t * math.pi / 32)) for t in range(65)]
    ],
}


def figure(function: Callable[[], None]) -> Callable[[], None]:
    """Register a figure."""
    FIGURES[function.__name__] = function
    return function


def save(name: str) -> None:
    """Save the current matplotlib figure."""
    plt.savefig(OUTPUT / f"{name}.png", dpi=120, bbox_inches="tight", transparent=True)
    plt.close("all")


@figure
def clip_geometry() -> None:
    """Mount Etna, masked outside a circle."""
    raster = elv.get_elev_raster(ETNA, zoom=11, clip="geometry", verbose=False)
    _, ax = plt.subplots(figsize=(6, 5))
    raster.show(cmap="terrain", ax=ax)
    save("clip_geometry")


@figure
def antimeridian() -> None:
    """Taveuni, across the antimeridian."""
    raster = elv.get_elev_raster((179.6, -17.3, -179.6, -16.5), zoom=9, verbose=False)
    _, ax = plt.subplots(figsize=(6, 6))
    raster.show(cmap="terrain", clip_zero=True, ax=ax)
    ax.axvline(20037508.34, color="black", linewidth=0.8, linestyle="--")
    ax.annotate("180°", (20037508.34, ax.get_ylim()[1]), xytext=(4, -14), textcoords="offset points")
    save("antimeridian")


@figure
def sources() -> None:
    """Compare the AWS Terrain Tiles and the Copernicus DEM on the Aiguille Verte."""
    bbox = (6.92, 45.92, 6.98, 45.95)
    rasters = {
        "AWS Terrain Tiles (zoom 13)": elv.get_elev_raster(bbox, zoom=13, verbose=False),
        "Copernicus DEM GLO-30": elv.get_elev_raster(bbox, source="copernicus", crs="EPSG:3857", verbose=False),
        "Copernicus DEM GLO-90": elv.get_elev_raster(bbox, source="copernicus-90", crs="EPSG:3857", verbose=False),
    }
    _, axes = plt.subplots(1, 3, figsize=(15, 4.5))
    for ax, (title, raster) in zip(axes, rasters.items(), strict=True):
        raster.show(cmap="terrain", ax=ax, show_extras=False)
        ax.set_title(title)
    save("sources")


@figure
def profile() -> None:
    """Plot the profile from Chamonix to the summit of Mont Blanc."""
    elevations = elv.get_elev_profile([(6.8694, 45.9237), (6.8652, 45.8326)], resolution=30, verbose=False)
    ax = elevations.plot()
    ax.set_title("Chamonix - Mont Blanc")
    save("profile")


@figure
def terrain() -> None:
    """Show the slope, aspect, hillshade and shaded elevation of the Mont Blanc massif."""
    raster = elv.get_elev_raster((6.75, 45.75, 7.0, 45.95), zoom=12, verbose=False)
    _, axes = plt.subplots(2, 2, figsize=(11, 9))
    panels = [
        (raster.slope(), "magma", "Slope (°)", {}),
        (raster.aspect(), "twilight", "Aspect (°)", {}),
        (raster.hillshade(), "gray", "Hillshade", {}),
        (raster, "terrain", "Elevation with hillshade (m)", {"hillshade": True}),
    ]
    for ax, (image, cmap, title, options) in zip(axes.flat, panels, strict=True):
        image.show(cmap=cmap, ax=ax, **options)
        ax.set_title(title)
        ax.set_xticks([])
        ax.set_yticks([])
    plt.tight_layout()
    save("terrain")


@figure
def contours() -> None:
    """Draw the contour lines of the Mont Blanc massif over its shaded relief."""
    raster = elv.get_elev_raster((6.75, 45.75, 7.0, 45.95), zoom=12, verbose=False)
    lines = raster.contours(200, crs=None)
    _, ax = plt.subplots(figsize=(7, 7))
    raster.hillshade().show(cmap="gray", ax=ax, show_extras=False)
    colormap = plt.get_cmap("plasma")
    low, high = 800, 4800
    for feature in lines["features"]:
        level = feature["properties"]["elevation"]
        color = colormap((level - low) / (high - low))
        width = 1.2 if level % 1000 == 0 else 0.5
        for part in feature["geometry"]["coordinates"]:
            xs, ys = zip(*part, strict=True)
            ax.plot(xs, ys, color=color, linewidth=width)
    save("contours")


@figure
def stl() -> None:
    """Render the STL model of the Mont Blanc massif with PyVista, as a slicer would show it."""
    import pyvista as pv

    raster = elv.get_elev_raster((6.75, 45.75, 7.0, 45.95), zoom=10, verbose=False)
    path = OUTPUT / "mont_blanc.stl"
    raster.to_stl(path, width_mm=150, zscale=1.5)
    mesh = pv.read(path)
    path.unlink()
    plotter = pv.Plotter(off_screen=True, window_size=(1000, 620))
    plotter.add_mesh(mesh, color="#d9d4cc", specular=0.2)
    plotter.set_background("white")
    plotter.camera_position = "iso"
    plotter.camera.elevation = -10
    plotter.camera.zoom(1.35)
    plotter.screenshot(OUTPUT / "stl.png")
    plotter.close()


@figure
def rotation() -> None:
    """Write a small video of the camera turning around the Mont Blanc massif."""
    raster = elv.get_elev_raster((6.75, 45.75, 7.0, 45.95), zoom=10, verbose=False)
    raster.animate_3d(OUTPUT / "rotation.gif", frames=36, fps=12, size=(360, 225), zscale=1.5, zoom=1.6, verbose=False)


def main(names: list[str]) -> None:
    """Generate the figures given on the command line, or all of them."""
    OUTPUT.mkdir(parents=True, exist_ok=True)
    elv.settings.ask_confirmation = False
    for name in names or FIGURES:
        print(f"Generating {name}...")  # noqa: T201
        FIGURES[name]()


if __name__ == "__main__":
    main(sys.argv[1:])
