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
