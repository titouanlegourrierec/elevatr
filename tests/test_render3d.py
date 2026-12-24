# Copyright (c) 2025 Titouan Le Gourrierec
"""Tests of the checks around the 3D views and videos (the rendering itself needs network access and OpenGL)."""

import importlib.util
from collections.abc import Callable
from pathlib import Path

import pytest

from elevatr import Raster, _render3d


MakeRaster = Callable[..., Raster]


@pytest.mark.parametrize("name", ["video.avi", "video", "video.png"])
def test_animate_needs_a_gif_or_mp4(make_raster: MakeRaster, tmp_path: Path, name: str) -> None:
    """Only GIF and MP4 videos are written."""
    with pytest.raises(ValueError, match=r"\.gif or \.mp4"):
        make_raster().animate_3d(tmp_path / name)


@pytest.mark.parametrize(
    ("options", "match"),
    [
        ({"frames": 0}, "frames"),
        ({"fps": -1}, "fps"),
        ({"fps": 2.5}, "fps"),
        ({"size": (0, 100)}, "width"),
        ({"size": (100, True)}, "height"),
    ],
)
def test_animate_checks_its_numbers(make_raster: MakeRaster, tmp_path: Path, options: dict, match: str) -> None:
    """frames, fps and size must be positive integers."""
    with pytest.raises(ValueError, match=match):
        make_raster().animate_3d(tmp_path / "video.gif", **options)


def test_missing_3d_dependencies(monkeypatch: pytest.MonkeyPatch) -> None:
    """A clear message names the missing packages and the extra to install."""
    real_find_spec = importlib.util.find_spec
    monkeypatch.setattr(_render3d, "find_spec", lambda name: None if name == "pyvista" else real_find_spec(name))
    with pytest.raises(ImportError, match=r"elevatr\[3d\].*missing: pyvista"):
        _render3d.check_3d_dependencies()


@pytest.mark.parametrize(("suffix", "missing"), [(".gif", "imageio"), (".mp4", "imageio-ffmpeg")])
def test_missing_video_dependencies(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, suffix: str, missing: str
) -> None:
    """Videos name the missing packages before rendering anything."""
    absent = {"imageio", "imageio_ffmpeg"} if missing == "imageio" else {"imageio_ffmpeg"}
    monkeypatch.setattr(_render3d, "find_spec", lambda name: None if name in absent else object())
    with pytest.raises(ImportError, match=rf"elevatr\[video\].*{missing}"):
        _render3d.animate_mesh(
            tmp_path / "model.obj",
            tmp_path / "texture.png",
            tmp_path / f"video{suffix}",
            phi=30,
            theta=0,
            zoom=1,
            light_intensity=0.5,
            frames=10,
            fps=10,
            window_size=(320, 240),
        )
