# Copyright (c) 2025 Titouan Le Gourrierec
"""3D rendering with optional dependencies: contextily for the basemap and pyvista for the rendering."""

import math
from importlib.util import find_spec
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import numpy as np

from ._validation import BBox


_MISSING_VIDEO_DEPENDENCIES = "Videos require extra dependencies. Install them with: pip install 'elevatr[video]'"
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


def _import_pyvista() -> Any:  # noqa: ANN401
    """Import pyvista, with an explicit message when it is missing."""
    try:
        import pyvista as pv
    except ModuleNotFoundError as e:
        raise ImportError(_MISSING_3D_DEPENDENCIES) from e
    return pv


def textured_plotter(  # pragma: no cover - needs an OpenGL context
    obj_path: Path,
    texture_path: Path,
    *,
    off_screen: bool,
    light_intensity: float,
    phi: float,
    theta: float,
    zoom: float,
    window_size: tuple[int, int] | None = None,
    notebook: bool | None = None,
) -> Any:  # noqa: ANN401
    """
    Build a PyVista plotter showing a textured OBJ mesh, with the camera in place.

    Args:
        obj_path (Path): The OBJ mesh.
        texture_path (Path): The texture image.
        off_screen (bool): Render off screen, without a window.
        light_intensity (float): Intensity of the light.
        phi (float): Elevation angle of the camera, in degrees.
        theta (float): Azimuth of the camera, in degrees.
        zoom (float): Zoom of the camera.
        window_size (tuple[int, int] | None, optional): Size of the image, in pixels.
        notebook (bool | None, optional): Whether to show the plotter in a Jupyter notebook. None lets PyVista
            decide.

    Returns:
        pyvista.Plotter: The plotter; close it when done.

    Raises:
        ImportError: If pyvista is not installed.

    """
    pv = _import_pyvista()
    mesh = pv.read(obj_path)
    texture = pv.read_texture(texture_path)

    x_min, x_max, y_min, y_max, z_min, z_max = mesh.bounds
    center = ((x_min + x_max) / 2, (y_min + y_max) / 2, (z_min + z_max) / 2)
    distance = 2 * max(x_max - x_min, y_max - y_min, z_max - z_min)

    options: dict[str, Any] = {"off_screen": off_screen}
    if window_size is not None:
        options["window_size"] = window_size
    if notebook is not None:
        options["notebook"] = notebook
    plotter = pv.Plotter(**options)
    plotter.add_mesh(mesh, texture=texture)
    plotter.camera.position = (center[0] + distance, center[1] + distance, center[2])
    plotter.camera.focal_point = center
    plotter.camera.zoom(zoom)
    plotter.camera.elevation = phi
    plotter.camera.azimuth = theta

    light = pv.Light()
    light.intensity = light_intensity
    plotter.add_light(light)
    return plotter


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
    plotter = textured_plotter(
        obj_path, texture_path, off_screen=True, light_intensity=light_intensity, phi=phi, theta=theta, zoom=zoom
    )
    try:
        plotter.screenshot(output_path, transparent_background=transparent_background, scale=render_quality)
    finally:
        plotter.close()


def show_interactive(  # pragma: no cover - needs an OpenGL context
    obj_path: Path,
    texture_path: Path,
    *,
    phi: float,
    theta: float,
    zoom: float,
    light_intensity: float,
    jupyter_backend: str | None,
) -> Any:  # noqa: ANN401
    """
    Show a textured OBJ mesh in an interactive window, or in a Jupyter notebook.

    Args:
        obj_path (Path): The OBJ mesh.
        texture_path (Path): The texture image.
        phi (float): Elevation angle of the camera, in degrees.
        theta (float): Azimuth of the camera, in degrees.
        zoom (float): Zoom of the camera.
        light_intensity (float): Intensity of the light.
        jupyter_backend (str | None): The PyVista Jupyter backend, such as "trame" (interactive, needs
            ``pip install 'elevatr[jupyter]'``), "html" or "static". None uses PyVista's default.

    Returns:
        The widget displayed in Jupyter, or None in a window.

    """
    plotter = textured_plotter(
        obj_path, texture_path, off_screen=False, light_intensity=light_intensity, phi=phi, theta=theta, zoom=zoom
    )
    return plotter.show(jupyter_backend=jupyter_backend)


VIDEO_SUFFIXES = (".gif", ".mp4")


def animate_mesh(  # pragma: no cover - needs an OpenGL context
    obj_path: Path,
    texture_path: Path,
    output_path: Path,
    *,
    phi: float,
    theta: float,
    zoom: float,
    light_intensity: float,
    frames: int,
    fps: int,
    window_size: tuple[int, int],
) -> None:
    """
    Write a video of the camera turning around a textured OBJ mesh.

    Args:
        obj_path (Path): The OBJ mesh.
        texture_path (Path): The texture image.
        output_path (Path): The GIF or MP4 file to write.
        phi (float): Elevation angle of the camera, in degrees.
        theta (float): Azimuth of the camera at the start, in degrees.
        zoom (float): Zoom of the camera.
        light_intensity (float): Intensity of the light.
        frames (int): Number of images of one turn.
        fps (int): Images per second.
        window_size (tuple[int, int]): Size of the video, in pixels.

    Raises:
        ImportError: If imageio (and imageio-ffmpeg for MP4) is not installed.

    """
    missing = [name for name in ("imageio",) if find_spec(name) is None]
    if output_path.suffix.lower() == ".mp4" and find_spec("imageio_ffmpeg") is None:
        missing.append("imageio-ffmpeg")
    if missing:
        msg = f"{_MISSING_VIDEO_DEPENDENCIES} (missing: {', '.join(missing)})"
        raise ImportError(msg)

    if output_path.suffix.lower() == ".mp4":
        # Video codecs work on blocks of 16 pixels.
        window_size = (max(window_size[0] // 16, 1) * 16, max(window_size[1] // 16, 1) * 16)
    plotter = textured_plotter(
        obj_path,
        texture_path,
        off_screen=True,
        light_intensity=light_intensity,
        phi=phi,
        theta=theta,
        zoom=zoom,
        window_size=window_size,
    )
    try:
        if output_path.suffix.lower() == ".gif":
            plotter.open_gif(str(output_path), fps=fps)
        else:
            plotter.open_movie(str(output_path), framerate=fps, quality=7)
        # Turn around the vertical axis through the center of the model, at a constant height and distance. The
        # camera starts where textured_plotter puts it: at 45° from the x axis, plus theta.
        camera = plotter.camera
        center = np.array(camera.focal_point)
        distance = float(np.linalg.norm(np.array(camera.position) - center))
        elevation = math.radians(phi)
        for frame in range(frames):
            azimuth = math.radians(45 + theta + 360 * frame / frames)
            camera.position = tuple(
                center
                + distance
                * np.array(
                    [
                        math.cos(elevation) * math.cos(azimuth),
                        math.cos(elevation) * math.sin(azimuth),
                        math.sin(elevation),
                    ]
                )
            )
            camera.up = (0.0, 0.0, 1.0)
            plotter.write_frame()
    finally:
        plotter.close()
