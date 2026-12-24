# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.6.0] - Unreleased

### Fixed

- `Raster.to_obj()` stretched rasters in degrees (EPSG:4326), whose pixels are narrower than tall on the ground:
  the y axis is now scaled by the real height of a pixel, as in the new STL and glTF exports.
- `get_elev_raster(delete_cache=True)` and `Raster.quit()` deleted the whole cache folder, including files that
  elevatr did not create (for example a user's own `./cache` folder, or the current directory with
  `cache_folder="."`). Only the tiles downloaded by the call are now deleted, and the folder is only removed if the
  call created it.
- Reprojection shifted the raster by half a pixel and stretched it by one pixel. Rasters are now reprojected with
  `rasterio.warp.reproject`, cover the whole source footprint, and keep their nodata value.
- `nodata` pixels (-9999) were displayed as real values by `show()` and exported as deep pits by `to_obj()`. They are
  now hidden.
- `to_obj(solid=True)` added walls around every cell instead of only around the model: files were about 5 times too
  large.
- OBJ files with a texture did not declare the material (`usemtl`), so the texture was ignored by most 3D software.
  The texture path is now relative to the `.mtl` file.
- The 3D model and render caches were keyed on the raster bounds only: two rasters of the same area at different
  zoom levels shared the same model.
- `show_3d()` reprojected the user's raster to Web Mercator in place. It now works on a copy.
- The vertical scale of `to_obj()` and `show_3d()` used Web Mercator meters, which are stretched away from the
  equator: the relief was flattened by `cos(latitude)` (30% at 45°). It now uses the true size of a pixel on the
  ground. You may need a smaller `zscale` to get the same look as before.
- An interrupted download left a corrupt tile in the cache, which was then reused. Tiles are now written to a
  temporary file and moved into place once complete.
- `Raster(data)` with 2D data silently kept only the first row.
- `to_tif()` failed to write rasters that had been reprojected (invalid `bounds` creation option) and modified
  `raster.meta`.
- The CRS passed to `get_elev_raster` is checked before downloading anything.
- Bounding boxes with `min_lat > max_lat` are rejected with a clear message instead of producing a wrong raster.
- The wheel shipped top-level `tests` and `docs` packages.

### Changed

- The default `crs` of `get_elev_raster` is now `None`: the CRS of the source (EPSG:3857 for the AWS Terrain Tiles,
  as before).
- Tiles are downloaded in parallel (`settings.max_workers`, 8 by default) with a shared HTTP session and automatic
  retries (`settings.max_retries`, `settings.timeout`): large areas download several times faster.
- Tiles are merged one at a time and cropped during the merge: less memory and fewer open files. The crop is
  aligned on the pixel grid of the tiles, so pixel values are no longer resampled.
- The default cache folder is now the user cache folder of the operating system (`~/.cache/elevatr` on Linux,
  `~/Library/Caches/elevatr` on macOS) instead of `./cache`.
- Invalid arguments raise `TypeError` or `ValueError` instead of `AssertionError`.
- Download failures raise `elevatr.DownloadError` (a subclass of `RuntimeError`).
- When the estimated download is larger than `settings.min_size_for_confirmation`, `get_elev_raster` raises
  `elevatr.DownloadCancelledError` if the user declines, instead of returning `None`. In a non-interactive session
  (script, CI) it raises instead of blocking on `input()`.
- `Raster.reproject()` uses bilinear resampling by default (better for elevation data) and returns the raster. Use
  `resampling="nearest"` for the previous behavior.
- `Raster.show()` returns the matplotlib axes, accepts an `ax` argument, and no longer modifies the colormap passed
  to it.
- `Raster` is no longer a dataclass: `crs`, `transform`, `bounds`, `height`, `width`, `dtype`, `nodata` and
  `resolution` are read-only properties derived from `data` and `meta`, so they can no longer drift apart.
- With `clip="bbox"`, the raster is cropped on the pixel grid of the tiles, rounded outwards: it can be one pixel
  larger than before, and its values are exactly those of the tiles.
- elevatr no longer configures the root logger when imported. Progress messages are still shown with `verbose=True`.
- The `3d` extra no longer needs `geopandas` and `shapely`; `rioxarray` and `xarray` are no longer dependencies.
- Python 3.14 is supported, and the minimum versions of the dependencies are lower. `contourpy`, already needed by
  matplotlib, is now a direct dependency.

### Added

- `get_elev_raster` accepts geometries: GeoJSON dictionaries, shapely geometries, GeoPandas GeoDataFrames or any
  object with a `__geo_interface__`. With `clip="geometry"`, the pixels outside the polygons are masked.
- `Raster.clip(geometry)` masks the pixels outside a polygon and crops the raster to it.
- Bounding boxes crossing the antimeridian (`min_lon > max_lon`), including their reprojection.
- `elevatr.get_elev_points(points)` returns the elevation of points, reading only the tiles that contain them.
- `elevatr.get_elev_profile(line)` returns the elevation profile along a line or a GPX track, as a `Profile` with
  its length, ascent and descent, which can be plotted or saved to CSV.
- `Raster.slope()`, `Raster.aspect()` and `Raster.hillshade()`, computed with distances on the ground whatever the
  CRS, and `Raster.show(hillshade=True)` to draw the shaded relief over the colors.
- `Raster.contours(interval)` traces contour lines as a GeoJSON FeatureCollection, and can write them to a file.
- `Raster.to_stl()` writes a watertight binary STL for 3D printing, optionally scaled to a width in millimeters.
- `Raster.to_glb()` writes a binary glTF model with vertex colors from a colormap, for the web, Blender or game engines.
- `Raster.to_tif(cog=True)` writes a Cloud Optimized GeoTIFF.
- `Raster.to_xarray()` converts the raster to an `xarray.DataArray` with its CRS, with the new `xarray` extra.
- `Raster.show_3d(interactive=True)` opens the 3D model in an interactive window, or a widget in Jupyter, with the
  new `jupyter` extra.
- `Raster.animate_3d()` writes a GIF or MP4 video of the camera turning around the 3D model, with the new `video`
  extra.
- An `elevatr` command (also `python -m elevatr`) with `raster`, `point`, `profile`, `contours` and `clear-cache`
  subcommands.
- `get_elev_raster(..., source="copernicus")` reads the Copernicus DEM GLO-30 (or GLO-90 with `"copernicus-90"`),
  a homogeneous global surface model. Only the needed part of each tile is read over HTTP.
- `get_elev_raster(..., resolution=30)` picks the zoom level from the wanted size of a pixel, in meters, and
  `Raster.ground_resolution` gives the size of a pixel on the ground, in meters, whatever the CRS.
- `elevatr.clear_cache()`, which only deletes the files created by elevatr.
- `get_elev_raster(..., resampling=...)` and `Raster.reproject(..., resampling=...)`.
- `Raster.copy()`, `Raster.to_numpy(masked=True)` and a readable `repr()`.
- `elevatr.ElevatrError`, `elevatr.DownloadError` and `elevatr.DownloadCancelledError`.
- `settings.max_workers`, `settings.timeout` and `settings.max_retries`.
- Type information for type checkers (`py.typed`).

### Deprecated

- `Raster.quit()`: use `elevatr.clear_cache()`.

### Removed

- The internal modules `elevatr.downloader`, `elevatr.utils`, `elevatr.raster_operations` and the
  `elevatr.get_elev_raster` module (the `elevatr.get_elev_raster` function is unchanged).
