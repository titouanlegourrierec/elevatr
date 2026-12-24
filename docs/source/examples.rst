🧭 Examples
===========

These examples show the main features of :kbd:`elevatr`, from choosing an area to exporting 3D models. They download
real data, so they need an internet connection; the snippets that read your own files are marked.

.. code-block:: python

    import elevatr as elv

----

Choosing the area
-----------------

Choosing the resolution
~~~~~~~~~~~~~~~~~~~~~~~

Instead of a zoom level, give the size of a pixel on the ground, in meters: :kbd:`elevatr` picks the lowest zoom level
whose pixels are at most that size everywhere in the area.

.. code-block:: python

    raster = elv.get_elev_raster((6.8, 45.8, 6.9, 45.9), resolution=30)  # zoom 11: pixels of 26.6 m
    raster.ground_resolution  # 26.6 (meters)

The zoom levels go from 0 (about 78 km per pixel at the equator) to 14 (about 5 m). The real precision depends on the
sources of the data (see :guilabel:`raster.imagery_sources`): often about 30 m outside the United States.

Choosing the data source
~~~~~~~~~~~~~~~~~~~~~~~~

The default source, the AWS Terrain Tiles, mixes many datasets and includes the sea floor. The Copernicus DEM is a
homogeneous surface model at 30 m (``"copernicus"``) or 90 m (``"copernicus-90"``), with no data over the sea. See
`Data Sources <data.html>`_ to compare them.

.. code-block:: python

    raster = elv.get_elev_raster((6.8, 45.8, 6.9, 45.9), source="copernicus")
    raster.crs  # CRS.from_epsg(4326): the native CRS of the source
    raster.imagery_sources  # 'Copernicus DEM GLO-30'

    raster = elv.get_elev_raster((6.8, 45.8, 6.9, 45.9), source="copernicus-90", crs="EPSG:2154")

.. image:: _static/examples/sources.png
    :width: 700
    :align: center
    :alt: The same area from the AWS Terrain Tiles and from the Copernicus DEM

Bounding boxes and geometries
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

:guilabel:`locations` is either a bounding box ``(min_lon, min_lat, max_lon, max_lat)`` in WGS84, or a geometry:
a GeoJSON dictionary, or any object with a ``__geo_interface__``, such as a shapely geometry or a GeoPandas
GeoDataFrame (converted to WGS84 if needed). The tiles covering the geometry's bounding box are downloaded.

.. code-block:: python

    mont_blanc = {
        "type": "Polygon",
        "coordinates": [[(6.80, 45.78), (6.92, 45.78), (6.92, 45.87), (6.80, 45.87), (6.80, 45.78)]],
    }
    raster = elv.get_elev_raster(mont_blanc, zoom=11)

With GeoPandas (your own file):

.. code-block:: python

    import geopandas as gpd

    lakes = gpd.read_file("lakes.geojson")  # any CRS
    raster = elv.get_elev_raster(lakes, zoom=10)

Clipping to a polygon
~~~~~~~~~~~~~~~~~~~~~

With :guilabel:`clip="geometry"`, the pixels outside the polygons are masked. :meth:`Raster.clip <elevatr.Raster.clip>`
does the same on an existing raster.

.. code-block:: python

    import math

    # A circle of about 17 km around Mount Etna (wider in longitude, which degrees are shorter)
    etna = {
        "type": "Polygon",
        "coordinates": [[
            (14.995 + 0.19 * math.cos(t * math.pi / 32), 37.751 + 0.15 * math.sin(t * math.pi / 32))
            for t in range(65)
        ]],
    }
    raster = elv.get_elev_raster(etna, zoom=11, clip="geometry")
    raster.show(cmap="terrain")

    # The same, in two steps
    raster = elv.get_elev_raster(etna, zoom=11)
    raster.clip(etna)

.. image:: _static/examples/clip_geometry.png
    :width: 500
    :align: center
    :alt: Elevation of Mount Etna, masked outside a circle

Crossing the antimeridian
~~~~~~~~~~~~~~~~~~~~~~~~~

A bounding box whose ``min_lon`` is larger than its ``max_lon`` crosses the antimeridian. The raster is continuous:
its x coordinates go beyond 180° (or beyond the edge of the Web Mercator world).

.. code-block:: python

    fiji = (179.6, -17.3, -179.6, -16.5)  # Taveuni and Vanua Levu, on both sides of 180°
    raster = elv.get_elev_raster(fiji, zoom=9)
    raster.show(cmap="terrain", clip_zero=True)

    raster.reproject("EPSG:4326").bounds  # (179.59..., -17.30..., 180.40..., -16.49...)

.. image:: _static/examples/antimeridian.png
    :width: 500
    :align: center
    :alt: Elevation of Taveuni, across the antimeridian

.. note::

    A box wider than 180° raises a warning: ``min_lon`` and ``max_lon`` were probably swapped. Polygons crossing the
    antimeridian are not supported: their longitudes are taken as they are, from -180° to 180°.

----

Points and profiles
-------------------

Elevation of points
~~~~~~~~~~~~~~~~~~~

:func:`elevatr.get_elev_points` returns the elevation of points, interpolated between the 4 nearest pixels. Only the
tiles containing the points are read, so points far apart are cheap. By default, the finest zoom level (14) is used.

.. code-block:: python

    summits = {
        "Mont Blanc": (6.8652, 45.8326),
        "Everest": (86.9250, 27.9881),
        "Kilimanjaro": (37.3556, -3.0674),
    }
    elevations = elv.get_elev_points(list(summits.values()))
    dict(zip(summits, elevations.round()))  # {'Mont Blanc': 4780.0, 'Everest': 8730.0, 'Kilimanjaro': 5832.0}

    # From the Copernicus DEM, which has no data over the sea (NaN)
    elv.get_elev_points([(6.8652, 45.8326), (-30.0, 45.0)], source="copernicus")  # array([4800.05..., nan])

With GeoPandas (your own file), add a column:

.. code-block:: python

    import geopandas as gpd

    stations = gpd.read_file("stations.geojson")
    stations["elevation"] = elv.get_elev_points(stations)

.. note::

    DEMs are smoothed: summits are usually a little lower than their official height.

Elevation profiles and GPX tracks
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

:func:`elevatr.get_elev_profile` samples the elevation along a line, every pixel of the data by default (or every
:guilabel:`step` meters). It returns a :class:`elevatr.Profile`, with its length, ascent and descent, that can be
plotted or saved to CSV.

.. code-block:: python

    # From Chamonix to the summit of Mont Blanc, as the crow flies
    profile = elv.get_elev_profile([(6.8694, 45.9237), (6.8652, 45.8326)], resolution=30)
    profile  # Profile(points=382, length=10.13 km, ascent=3748 m, descent=11 m, elevation=1032-4778 m)
    profile.plot()

.. image:: _static/examples/profile.png
    :width: 700
    :align: center
    :alt: Elevation profile from Chamonix to Mont Blanc

A GPX file is read directly: its tracks and routes are joined end to end (your own file):

.. code-block:: python

    profile = elv.get_elev_profile("hike.gpx", source="copernicus", step=10)
    print(f"{profile.length / 1000:.1f} km, +{profile.ascent:.0f} m / -{profile.descent:.0f} m")
    profile.to_csv("hike_profile.csv")

    import pandas as pd

    df = pd.DataFrame(profile.to_dict())  # distance, lon, lat, elevation

Lines can also be shapely LineStrings, GeoJSON dictionaries or GeoDataFrames.

----

Terrain analysis
----------------

Slope, aspect and shaded relief
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

:meth:`Raster.slope <elevatr.Raster.slope>`, :meth:`Raster.aspect <elevatr.Raster.aspect>` and
:meth:`Raster.hillshade <elevatr.Raster.hillshade>` return new rasters. Distances are measured on the ground, so the
results are right whatever the CRS: Web Mercator meters, which are stretched away from the equator, or degrees.

.. code-block:: python

    raster = elv.get_elev_raster((6.75, 45.75, 7.0, 45.95), zoom=12)  # the Mont Blanc massif

    slope = raster.slope()  # degrees, or units="percent"
    aspect = raster.aspect()  # degrees clockwise from the north, NaN on flat ground
    relief = raster.hillshade(azimuth=315, altitude=45)  # 0 (shadow) to 255 (lit)

    slope.show(cmap="magma")
    aspect.show(cmap="twilight")
    relief.show(cmap="gray")

    # Colors and shaded relief together
    raster.show(cmap="terrain", hillshade=True)

.. image:: _static/examples/terrain.png
    :width: 800
    :align: center
    :alt: Slope, aspect, hillshade and shaded elevation of the Mont Blanc massif

The results are rasters like any other: export them with :meth:`Raster.to_tif <elevatr.Raster.to_tif>`, or find the
steep areas with NumPy:

.. code-block:: python

    steep = (slope.to_numpy() > 30).mean()
    print(f"{steep:.0%} of the area is steeper than 30°")

Contour lines
~~~~~~~~~~~~~

:meth:`Raster.contours <elevatr.Raster.contours>` traces contour lines as a GeoJSON FeatureCollection, in WGS84 by
default, with one MultiLineString per level and its ``elevation`` as a property.

.. code-block:: python

    raster = elv.get_elev_raster((6.75, 45.75, 7.0, 45.95), zoom=12)
    lines = raster.contours(200, file_path="mont_blanc_contours.geojson")  # every 200 m
    len(lines["features"])  # one feature per level

    # Chosen levels, in the CRS of the raster
    lines = raster.contours(levels=[1000, 2000, 3000, 4000], crs=None)

Open the file in QGIS, or load it with GeoPandas:

.. code-block:: python

    import geopandas as gpd

    contours = gpd.read_file("mont_blanc_contours.geojson")
    contours.plot(column="elevation", cmap="terrain")

.. image:: _static/examples/contours.png
    :width: 600
    :align: center
    :alt: Contour lines of the Mont Blanc massif over its shaded relief

----

Exports
-------

3D printing (STL)
~~~~~~~~~~~~~~~~~

:meth:`Raster.to_stl <elevatr.Raster.to_stl>` writes a closed (watertight) model with walls and a flat base, ready for a
slicer. Give its printed width in millimeters, and exaggerate the relief if the area is flat.

.. code-block:: python

    raster = elv.get_elev_raster((6.75, 45.75, 7.0, 45.95), zoom=10)
    raster.to_stl("mont_blanc.stl", width_mm=150, zscale=1.5)  # about 15 MB

.. image:: _static/examples/stl.png
    :width: 500
    :align: center
    :alt: The STL model of the Mont Blanc massif

For printing, a few hundred pixels across are enough: each pixel gives two triangles, so a finer zoom level makes much
larger files (about 60 MB at zoom 11 here), not finer prints.

Web, Blender and game engines (glTF)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

:meth:`Raster.to_glb <elevatr.Raster.to_glb>` writes a binary glTF file, colored with a colormap and with smooth
normals. Drop it in `a glTF viewer <https://gltf-viewer.donmccurdy.com/>`_, Blender, three.js or Unity.

.. code-block:: python

    raster.to_glb("mont_blanc.glb", zscale=1.5, cmap="terrain")

Cloud Optimized GeoTIFF
~~~~~~~~~~~~~~~~~~~~~~~

With :guilabel:`cog=True`, :meth:`Raster.to_tif <elevatr.Raster.to_tif>` writes a Cloud Optimized GeoTIFF: tiled,
compressed and with overviews, so that GIS software and web maps read only the parts they need, even over HTTP.

.. code-block:: python

    raster.to_tif("mont_blanc.tif", compress="deflate", cog=True)

xarray
~~~~~~

:meth:`Raster.to_xarray <elevatr.Raster.to_xarray>` returns an ``xarray.DataArray`` with x and y coordinates, NaN for
missing pixels and the CRS in a ``spatial_ref`` coordinate, which `rioxarray <https://corteva.github.io/rioxarray>`_
understands. It needs the ``xarray`` extra: ``pip install "elevatr[xarray]"``.

.. code-block:: python

    import rioxarray  # optional: adds the .rio accessor

    data = raster.to_xarray()
    print(data.rio.crs)
    data.where(data > 3000).plot(cmap="magma")  # the areas above 3000 m

----

3D views and videos
-------------------

Interactive 3D in Jupyter
~~~~~~~~~~~~~~~~~~~~~~~~~

With :guilabel:`interactive=True`, :meth:`Raster.show_3d <elevatr.Raster.show_3d>` opens the model draped with its
satellite image in a view where the mouse turns, moves and zooms the camera: a window in a script, a widget in Jupyter.
The ``"trame"`` backend needs ``pip install "elevatr[3d,jupyter]"``; ``"html"`` makes a page that works without a
running Python server, such as on a notebook viewer.

.. code-block:: python

    raster = elv.get_elev_raster((6.75, 45.75, 7.0, 45.95), zoom=10)
    raster.show_3d(interactive=True, jupyter_backend="trame", zscale=1.5)

Turning video
~~~~~~~~~~~~~

:meth:`Raster.animate_3d <elevatr.Raster.animate_3d>` writes a GIF or MP4 video of the camera turning once around the
model. It needs ``pip install "elevatr[3d,video]"``.

.. code-block:: python

    raster.animate_3d("mont_blanc.mp4", zscale=1.5, zoom=1.6)  # 4 seconds in 1280 x 720
    raster.animate_3d("mont_blanc.gif", frames=60, fps=15, size=(480, 300), zscale=1.5, zoom=1.6)

.. image:: _static/examples/rotation.gif
    :width: 360
    :align: center
    :alt: The Mont Blanc massif turning

----

Command line
------------

Installing :kbd:`elevatr` adds an ``elevatr`` command (also ``python -m elevatr``), for scripts and quick downloads
without writing Python. Run ``elevatr --help`` or ``elevatr COMMAND --help`` for all the options.

Rasters, in any format given by the suffix of the output (GeoTIFF, PNG image, OBJ, STL or GLB model):

.. code-block:: bash

    elevatr raster --bbox 6.75 45.75 7.0 45.95 --resolution 30 -o mont_blanc.tif --cog --compress deflate
    elevatr raster --bbox -3.3 54.4 -2.9 54.6 --zoom 11 -o lake_district.png   # elevation with shaded relief
    elevatr raster --bbox 6.75 45.75 7.0 45.95 --zoom 12 --product slope -o slope.tif
    elevatr raster --bbox 6.75 45.75 7.0 45.95 --zoom 10 -o mont_blanc.stl --zscale 1.5 --width-mm 150
    elevatr raster --area etna.geojson --source copernicus --clip geometry -o etna.tif  # your own GeoJSON file

Points, as a CSV table on the standard output:

.. code-block:: bash

    elevatr point 6.8652 45.8326 86.925 27.9881 -70.0108 -32.6532 > summits.csv

.. code-block:: text

    lon,lat,elevation
    6.8652,45.8326,4780.36
    86.925,27.9881,8729.76
    -70.0108,-32.6532,6927.36

Profiles of a GPX track or of a line, with a summary:

.. code-block:: bash

    elevatr profile track.gpx -o profile.csv
    elevatr profile --line 6.8697 45.9237 6.8652 45.8326 --zoom 12 -o profile.png

.. code-block:: text

    points: 763
    length: 10.13 km
    ascent: 3751 m
    descent: 12 m
    min elevation: 1032 m
    max elevation: 4780 m

Contour lines, and the cache:

.. code-block:: bash

    elevatr contours --bbox 6.75 45.75 7.0 45.95 --zoom 12 --interval 100 -o contours.geojson
    elevatr clear-cache

The downloaded tiles are deleted after each command unless ``--keep-cache`` is given. ``--yes`` downloads large areas
without asking, and ``--quiet`` hides the progress messages.
