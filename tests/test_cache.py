# Copyright (c) 2025 Titouan Le Gourrierec
"""Tests of the cache folder handling."""

from pathlib import Path

import pytest

import elevatr as elv
from elevatr._cache import resolve_cache_folder, tile_path


ELEVATR_FILES = (
    "geotiff_3_1_2.tif",
    "geotiff_3_1_2.tif.abc123.part",
    "basemap_0123abcd.png",
    "raster_0123abcd.obj",
    "raster_0123abcd.mtl",
    "render_0123abcd.png",
)


def _fill(folder: Path, names: tuple[str, ...]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).write_text("x")


def test_clear_cache_only_deletes_elevatr_files(tmp_path: Path) -> None:
    """Files that elevatr did not create are never deleted, and the folder is kept."""
    _fill(tmp_path, ELEVATR_FILES)
    _fill(tmp_path, ("notes.txt", "my_dem.tif", "photo.png"))
    (tmp_path / "subfolder").mkdir()

    elv.clear_cache(tmp_path)

    assert sorted(path.name for path in tmp_path.iterdir()) == ["my_dem.tif", "notes.txt", "photo.png", "subfolder"]


def test_clear_cache_removes_the_folder_when_empty(tmp_path: Path) -> None:
    """A folder that only held elevatr files is removed."""
    folder = tmp_path / "cache"
    _fill(folder, ELEVATR_FILES)
    elv.clear_cache(str(folder))
    assert not folder.exists()


def test_clear_cache_defaults_to_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Without argument, settings.cache_folder is cleared."""
    folder = tmp_path / "default-cache"
    _fill(folder, ELEVATR_FILES)
    monkeypatch.setattr(elv.settings, "cache_folder", str(folder))
    elv.clear_cache()
    assert not folder.exists()


def test_clear_cache_on_missing_folder(tmp_path: Path) -> None:
    """Clearing a folder that does not exist does nothing."""
    elv.clear_cache(tmp_path / "missing")


def test_resolve_cache_folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The folder comes from the argument, else from the settings, and ~ is expanded."""
    monkeypatch.setattr(elv.settings, "cache_folder", str(tmp_path))
    assert resolve_cache_folder(None) == tmp_path
    assert resolve_cache_folder("~/x") == Path.home() / "x"
    with pytest.raises(TypeError, match="cache_folder"):
        resolve_cache_folder(42)  # ty: ignore[invalid-argument-type]


def test_default_cache_folder_is_not_the_working_directory() -> None:
    """The default cache lives in the user cache folder, never in the current directory."""
    import importlib

    from elevatr import settings

    default = importlib.reload(settings).cache_folder
    assert Path(default).is_absolute()
    assert "elevatr" in default


def test_tile_path(tmp_path: Path) -> None:
    """Tile file names keep the format of previous versions, so existing caches stay valid."""
    assert tile_path(tmp_path, 3, 1, 2) == tmp_path / "geotiff_3_1_2.tif"
