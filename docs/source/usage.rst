👨‍💻 Usage examples
=====================

Getting Started: Installing Elevatr
------------------------------------

First things first: install the latest version of :kbd:`elevatr` using the command below.

.. code-block:: bash

    pip install elevatr

To render 3D views, install the optional dependencies too:

.. code-block:: bash

    pip install "elevatr[3d]"

Other optional dependencies add more features:

.. code-block:: bash

    pip install "elevatr[3d,jupyter]"  # interactive 3D views in Jupyter
    pip install "elevatr[3d,video]"    # videos turning around the 3D model
    pip install "elevatr[xarray]"      # conversion to xarray

----

1. Downloading Raster Elevation Data ⬇️
----------------------------------------

Let’s dive into a simple example of how to download raster elevation data with :kbd:`elevatr`. Here’s how it works:

.. code-block:: python

    import elevatr as elv

    # Define the bounding box of the area of interest (min_lon, min_lat, max_lon, max_lat)
    bbx = (-5.14, 41.33, 9.56, 51.09)

    # Set the level of precision (between 0 and 14)
    zoom = 6

    # Access the elevation data
    # You can choose the crs of the output raster
    raster = elv.get_elev_raster(locations=bbx, zoom=zoom, crs="EPSG:3857")

Tiles are downloaded in parallel and stored in a cache folder (by default the user cache folder of your
operating system, such as ``~/.cache/elevatr`` on Linux). Use these parameters to manage it:

* :guilabel:`cache_folder` : Specify where to store the tiles.

* :guilabel:`use_cache` : Reuse the tiles already in the cache folder.

* :guilabel:`delete_cache` : Delete the tiles downloaded by the call once the raster is built (the default). Set it to
  :guilabel:`False` to keep them for later calls. Files that were already in the folder are never deleted.

Global settings, such as the default cache folder or the number of parallel downloads, live in
:guilabel:`elevatr.settings`:

.. code-block:: python

    elv.settings.cache_folder = "/data/elevatr-cache"
    elv.settings.max_workers = 16
    elv.settings.ask_confirmation = False  # do not ask before downloads larger than 1 GB

For more details, check out the `full documentation <documentation.html>`_.

-----

2. Use the Raster 🗺️
---------------------

The :guilabel:`Raster` class in elevatr makes working with raster data intuitive and enjoyable. Here’s what you can do:

Visualizing the Raster Data
~~~~~~~~~~~~~~~~~~~~~~~~~~~

Want to see your elevation data? No problem!

.. code-block:: python

    raster.show(cmap='terrain', clip_zero=True)

And here’s an example of what you might see:

.. image:: _static/raster_example.png
    :width: 400
    :align: center

.. note::

   You can customize the visualization by setting the :guilabel:`show_extras` parameter to :guilabel:`False` to remove any additional visual elements. Additionally, you can save the generated image by specifying a file path using the :guilabel:`file_path` parameter. :guilabel:`show` returns the matplotlib axes, and accepts an :guilabel:`ax` parameter to draw in your own figure.

Converting the Raster to a NumPy Array
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Need the data in array format for further processing? It’s just as easy:

.. code-block:: python

    raster_array = raster.to_numpy()

    # Missing pixels (nodata) can be masked:
    masked_array = raster.to_numpy(masked=True)

Sample output:

.. code-block:: python

    array([[  -75,   -76,   -77, ...,    56,    57,    57],
           [  -77,   -78,   -78, ...,    56,    56,    56],
           [  -78,   -79,   -79, ...,    56,    55,    55],
           ...,
           [  853,   861,   863, ..., -1513, -1601, -1648],
           [  839,   847,   857, ..., -1568, -1646, -1677],
           [  819,   823,   830, ..., -1631, -1722, -1773]], dtype=int16)

Saving the Raster as a GeoTIFF File
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Want to keep your elevation data for later? Save it as a GeoTIFF file:

.. code-block:: python

    raster.to_tif('elevation.tif')

Reprojecting the Raster to a Different Coordinate Reference System (CRS)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Need to reproject your raster data? No problem! Here’s how you can do it:

.. note::

   This method updates the raster in place (and returns it). Use :guilabel:`raster.copy().reproject(...)` to keep the original.

.. code-block:: python

    raster.reproject(crs="EPSG:4326")

    # Bilinear resampling is used by default; use nearest to keep the original values:
    raster.reproject(crs="EPSG:2154", resampling="nearest")

Here's an example of different reprojected raster data:

.. image:: _static/reprojected_rasters.png
    :width: 800
    :align: center

Accessing the Raster metadata:
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

* :guilabel:`resolution` : Get the resolution of the raster.

.. code-block:: python

    raster.resolution

>>> {'x': 1224.8882616638757, 'y': 1224.8882616638757, 'unit': 'metre'}

* :guilabel:`imagery_sources` : Get the sources of the imagery.

.. code-block:: python

    raster.imagery_sources

>>> 'etopo1, gmted'

Visualizing the Raster in 3D
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Want to explore your elevation data in three dimensions? Here's how to render a stunning 3D view:

.. code-block:: python

    raster.show_3d(
        solid=True,
        light_intensity=0.5,
        transparent_background=True,
        zscale=40,
        phi=30,
        theta=180,
        file_path="elevation.png",
    )

Here’s an example of what your 3D visualization might look like:

.. image:: _static/3d_raster_example.png
    :width: 400
    :align: center

Exporting a 3D Model
~~~~~~~~~~~~~~~~~~~~

Export the raster as a Wavefront OBJ mesh, to open it in Blender or to 3D print it with :guilabel:`solid=True`:

.. code-block:: python

    raster.to_obj("elevation.obj", zscale=2, solid=True)

Clearing the Cache
~~~~~~~~~~~~~~~~~~

Done working with elevatr? Delete the tiles, basemaps and 3D renders stored in the cache folder:

.. code-block:: python

    elv.clear_cache()

Only the files created by elevatr are deleted.

----

That’s it! You’re ready to start exploring elevation data with elevatr. Whether you’re visualizing, analyzing, or saving, this library has got you covered. Happy mapping! 🌍⭐
