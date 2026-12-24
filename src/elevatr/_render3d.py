# Copyright (c) 2025 Titouan Le Gourrierec
"""3D rendering with optional dependencies: contextily for the basemap and pyvista for the rendering."""

from importlib.util import find_spec
from pathlib import Path

import matplotlib.pyplot as plt

from ._validation import BBox


_MISSING_3D_DEPENDENCIES = "3D visualization requires extra dependencies. Install them with: pip install 'elevatr[3d]'"


def check_3d_dependencies() -> None:
    """
    Check that the optional 3D dependencies are installed.

    Raises:
        ImportError: If contextily or pyvista is missing.

    """
    missing = [name for name in ("contextily", "pyvista") if find_spec(name) is None]
    if missing:
        msg = f"{_MISSING_3D_DEPENDENCIES} (missing: {', '.join(missing)})"
        raise ImportError(msg)


def download_basemap(bounds: BBox, file_path: str | Path, zoom: str | int = "auto") -> None:
    """
    Download a satellite image (Esri World Imagery) of an area.

    Args:
        bounds (BBox): ``(min_x, min_y, max_x, max_y)`` in Web Mercator (EPSG:3857).
        file_path (str | Path): The PNG file to write.
        zoom (str | int, optional): Zoom level of the image, or ``"auto"`` to choose it from the extent.

    Raises:
        ImportError: If contextily is not installed.

    """
    try:
        import contextily as ctx
    except ModuleNotFoundError as e:  # pragma: no cover
        raise ImportError(_MISSING_3D_DEPENDENCIES) from e

    fig, ax = plt.subplots()
    try:
        ax.set_xlim(bounds[0], bounds[2])
        ax.set_ylim(bounds[1], bounds[3])
        ax.axis("off")
        ctx.add_basemap(
            ax,
            crs="EPSG:3857",
            source=ctx.providers.Esri.WorldImagery,  # ty: ignore[unresolved-attribute]
            attribution=False,
            zoom=zoom,
        )
        fig.savefig(file_path, bbox_inches="tight", pad_inches=0, dpi=300)
    finally:
        plt.close(fig)


def render_mesh(  # pragma: no cover - needs an OpenGL context
    obj_path: Path,
    texture_path: Path,
    output_path: Path,
    *,
    phi: float,
    theta: float,
    zoom: float,
    light_intensity: float,
    transparent_background: bool,
    render_quality: int,
) -> None:
    """
    Render a textured OBJ mesh to a PNG image, off screen.

    Args:
        obj_path (Path): The OBJ mesh.
        texture_path (Path): The texture image.
        output_path (Path): The PNG image to write.
        phi (float): Elevation angle of the camera, in degrees.
        theta (float): Azimuth of the camera, in degrees.
        zoom (float): Zoom of the camera.
        light_intensity (float): Intensity of the light.
        transparent_background (bool): Whether the background is transparent.
        render_quality (int): Scale factor of the image.

    Raises:
        ImportError: If pyvista is not installed.

    """
    try:
        import pyvista as pv
    except ModuleNotFoundError as e:
        raise ImportError(_MISSING_3D_DEPENDENCIES) from e

    mesh = pv.read(obj_path)
    texture = pv.read_texture(texture_path)

    x_min, x_max, y_min, y_max, z_min, z_max = mesh.bounds
    center = ((x_min + x_max) / 2, (y_min + y_max) / 2, (z_min + z_max) / 2)
    distance = 2 * max(x_max - x_min, y_max - y_min, z_max - z_min)

    plotter = pv.Plotter(off_screen=True)
    try:
        plotter.add_mesh(mesh, texture=texture)
        plotter.camera.position = (center[0] + distance, center[1] + distance, center[2])
        plotter.camera.focal_point = center
        plotter.camera.zoom(zoom)
        plotter.camera.elevation = phi
        plotter.camera.azimuth = theta

        light = pv.Light()
        light.intensity = light_intensity
        plotter.add_light(light)

        plotter.screenshot(output_path, transparent_background=transparent_background, scale=render_quality)
    finally:
        plotter.close()
