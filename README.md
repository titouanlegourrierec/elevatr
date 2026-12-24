<!---------------------------------------------->

<a name="readme-top"></a>

<!---------------------------------------------->

<h1 align="center">
  <br>
  <a href="https://github.com/titouanlegourrierec/elevatr"><img src="https://raw.githubusercontent.com/titouanlegourrierec/elevatr/main/assets/elv.png" alt="elevatr" width="120"></a>
  <br>
  elevatr
  <br>
</h1>

<h4 align="center">A Python package to simplify downloading and processing elevation data. </br>Enjoy exploring the heights of the world with <span style="color:#C49977">elevatr</span>! 🏔️🚀</h4>

<!---------------------------------------------->

<p align="center">
  <a href="https://pypi.org/project/elevatr/">
  <img src="https://img.shields.io/pypi/v/elevatr.svg"
    alt="PyPI Version">
  </a>
  <a href="https://pepy.tech/projects/elevatr?timeRange=threeMonths&category=version&includeCIDownloads=true&granularity=weekly&viewType=line&versions=Total%2C0.*">
  <img src="https://static.pepy.tech/badge/elevatr"
    alt="Downloads">
  </a>
  <a href="https://github.com/titouanlegourrierec/elevatr/blob/main/LICENSE">
  <img src="https://img.shields.io/badge/License-MIT-green.svg"
    alt="MIT License">
  </a>
  <a href="https://github.com/titouanlegourrierec/elevatr/actions/workflows/ci.yml">
  <img src="https://github.com/titouanlegourrierec/elevatr/actions/workflows/ci.yml/badge.svg"
    alt="CI status">
  </a>
  <a href="https://elevatr.readthedocs.io/">
  <img src="https://readthedocs.org/projects/elevatr/badge/?version=latest"
    alt="Docs status">
  </a>
  <a href="https://codecov.io/gh/titouanlegourrierec/elevatr">
  <img src="https://codecov.io/gh/titouanlegourrierec/elevatr/graph/badge.svg?token=zOM5QzMre6"
    alt="Coverage">
  </a>
  <a href="https://github.com/astral-sh/ruff">
  <img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json"
    alt="Code Style: Ruff">
  </a>
  <a href="https://github.com/astral-sh/ty">
  <img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ty/main/assets/badge/v0.json"
    alt="Type Checking: Ty">
  </a>
</p>

<p align="center">
    <br />
    <a href="https://elevatr.readthedocs.io/"><strong>Explore the docs »</strong></a>
    <br />
  </p>

<!---------------------------------------------->

## 🌄 Overview

`elevatr` is a Python library designed for downloading and processing elevation data. It is particularly useful for geospatial analyses and visualizations. The library supports high-resolution raster data and offers easy-to-use tools for displaying and exporting elevation information. 🗺️📊

### ✨ Features

- 📥 **Rasters** of any area: a bounding box, a GeoJSON or shapely geometry, or a GeoDataFrame, clipped to polygons if you want, even across the antimeridian. Choose a zoom level or a resolution in meters.
- 🌐 **Two sources**: the AWS Terrain Tiles (land and sea floor, up to ~5 m) and the Copernicus DEM GLO-30 / GLO-90.
- 📍 **Points and profiles**: the elevation of points, and the profile of a line or a GPX track with its length, ascent and descent.
- ⛰️ **Terrain analysis**: slope, aspect, hillshade and contour lines (GeoJSON).
- 💾 **Exports**: GeoTIFF and Cloud Optimized GeoTIFF, xarray, and 3D models (OBJ, STL for 3D printing, glTF for the web).
- 🏔️ **3D**: renders draped with satellite imagery, interactive views in Jupyter, and turning videos.
- 💻 **Command line**: `elevatr raster`, `point`, `profile` and `contours`.

See the [examples](https://elevatr.readthedocs.io/en/latest/examples.html) for each of them.

<!---------------------------------------------->

## 📦 Installation

To install `elevatr`, run the following command:

```bash
pip install elevatr
```

Optional dependencies add more features:

```bash
pip install "elevatr[3d]"          # 3D renders draped with satellite imagery
pip install "elevatr[3d,jupyter]"  # interactive 3D views in Jupyter
pip install "elevatr[3d,video]"    # videos turning around the 3D model
pip install "elevatr[xarray]"      # conversion to xarray
```

<!---------------------------------------------->

## 🛠️ How To Use

### 📥 Download Elevation Data

Here is a simple example of how to use `elevatr` to download elevation data:

```python
import elevatr as elv

# Define the bounding box of the area of interest (min_lon, min_lat, max_lon, max_lat)
bbx = (-5.14, 41.33, 9.56, 51.09)

# Set the level of precision (between 0 and 14)
zoom = 6

# Access the elevation data
raster = elv.get_elev_raster(locations=bbx, zoom=zoom)
```

> **📝 Note:**
> Please choose the zoom level incrementally, a high level of zoom on a large area can take a lot of time and memory.
> Downloads estimated above 1 GB ask for confirmation first (see `elv.settings`).

Tiles are downloaded in parallel and cached in the user cache folder of your system. Set `delete_cache=False` to keep
them for later calls, and call `elv.clear_cache()` to delete them.

### 🖼️ Display the elevation data:

```python
raster.show(cmap="terrain", clip_zero=True)
```

#### 🌍 Example output:

<div style="text-align: center;">
    <img src="https://raw.githubusercontent.com/titouanlegourrierec/elevatr/main/assets/raster_example.png" alt="alt text" width="50%">
</div>

### 🏔️ Visualize in 3D

```python
raster.show_3d(
    solid=True,
    light_intensity=0.5,
    transparent_background=True,
    zscale=40,
    phi=30,
    theta=180,
    file_path="elevation.png",
)
```

Render a stunning 3D view of your elevation data! 🌐✨

#### 🌍 Example output:

<div style="text-align: center;">
    <img src="https://raw.githubusercontent.com/titouanlegourrierec/elevatr/main/assets/3d_raster_example.png" alt="alt text" width="50%">
</div>

### 💾 Save to TIFF File

```python
raster.to_tif("elevation.tif")
```

Save your elevation data to a TIFF file for further use! 🗂️✨

### 🖨️ Export a 3D Model

```python
raster.to_obj("elevation.obj", zscale=2, solid=True)
```

Open it in Blender, or 3D print it! 🧱 For printers and the web, `raster.to_stl("model.stl", width_mm=150)` and
`raster.to_glb("model.glb")` write watertight STL and colored glTF models.

### 📍 Points and Profiles

```python
elv.get_elev_points([(6.8652, 45.8326), (86.925, 27.9881)])  # array([4780.4, 8729.8])

profile = elv.get_elev_profile("track.gpx")  # or a list of (lon, lat) vertices
print(profile.length, profile.ascent, profile.descent)
profile.plot()
```

### ⛰️ Terrain Analysis

```python
raster = elv.get_elev_raster((6.75, 45.75, 7.0, 45.95), resolution=30)  # zoom picked from the resolution
slope, aspect, relief = raster.slope(), raster.aspect(), raster.hillshade()
raster.show(cmap="terrain", hillshade=True)
raster.contours(100, file_path="contours.geojson")
```

### 💻 Command Line

```bash
elevatr raster --bbox 6.75 45.75 7.0 45.95 --resolution 30 -o mont_blanc.tif --cog
elevatr point 6.8652 45.8326 86.925 27.9881
elevatr profile track.gpx -o profile.csv
```

<!---------------------------------------------->

## 🌐 Data Sources

By default, `elevatr` reads the [AWS Terrain Tiles](https://registry.opendata.aws/terrain-tiles/), described below.
With `source="copernicus"` (or `"copernicus-90"`), it reads the
[Copernicus DEM](https://registry.opendata.aws/copernicus-dem/) GLO-30 (or GLO-90), a homogeneous global surface model
with no data over the sea. See the [data sources](https://elevatr.readthedocs.io/en/latest/data.html) page to choose.

### List of Sources

The underlying data sources are a mix of:

- **[3DEP](http://nationalmap.gov/elevation.html)**: Formerly NED and NED Topobathy in the United States, 10 meters outside of Alaska, 3 meters in select land and territorial water areas.
- **[ArcticDEM](http://nga.maps.arcgis.com/apps/MapSeries/index.html?appid=cf2fba21df7540fb981f8836f2a97e25)**: Strips of 5 meter mosaics across all of the land north of 60° latitude, including Alaska, Canada, Greenland, Iceland, Norway, Russia, and Sweden.
- **[CDEM](http://geogratis.gc.ca/api/en/nrcan-rncan/ess-sst/c40acfba-c722-4be1-862e-146b80be738e.html)**: Canadian Digital Elevation Model in Canada, with variable spatial resolution (from 20-400 meters) depending on the latitude.
- **[data.gov.uk](http://environment.data.gov.uk/ds/survey/index.jsp#/survey)**: 2 meters over most of the United Kingdom.
- **[data.gv.at](https://www.data.gv.at/katalog/dataset/b5de6975-417b-4320-afdb-eb2a9e2a1dbf)**: 10 meters over Austria.
- **[ETOPO1](https://www.ngdc.noaa.gov/mgg/global/global.html)**: For ocean bathymetry, 1 arc-minute resolution globally.
- **[EUDEM](https://www.eea.europa.eu/data-and-maps/data/eu-dem#tab-original-data)**: In most of Europe at 30 meter resolution, including Albania, Austria, Belgium, Bosnia and Herzegovina, Bulgaria, Croatia, Cyprus, Czechia, Denmark, Estonia, Finland, France, Germany, Greece, Hungary, Iceland, Ireland, Italy, Kosovo, Latvia, Liechtenstein, Lithuania, Luxembourg, Macedonia, Malta, Montenegro, Netherlands, Norway, Poland, Portugal, Romania, Serbia, Slovakia, Slovenia, Spain, Sweden, Switzerland, and United Kingdom.
- **[Geoscience Australia's DEM of Australia](https://ecat.ga.gov.au/geonetwork/srv/eng/search#!22be4b55-2465-4320-e053-10a3070a5236)**: 5 meters around coastal regions in South Australia, Victoria, and Northern Territory.
- **[GMTED](http://topotools.cr.usgs.gov/gmted_viewer/)**: Globally, coarser resolutions at 7.5", 15", and 30" in land areas.
- **[INEGI](http://en.www.inegi.org.mx/temas/mapas/relieve/continental/)**: Continental relief in Mexico.
- **[Kartverket](http://data.kartverket.no/download/content/digital-terrengmodell-10-m-utm-33)**: Digital Terrain Model, 10 meters over Norway.
- **[LINZ](https://data.linz.govt.nz/layer/1768-nz-8m-digital-elevation-model-2012/)**: 8 meters over New Zealand.
- **[SRTM](https://lta.cr.usgs.gov/SRTM)**: Globally except high latitudes, 30 meters (90 meters nominal quality) in land areas.

### Data Sources per Zoom Level

| Zoom | Ocean | Land |
|------|-------|------|
| **0** | `ETOPO1` | `ETOPO1` |
| **1** | `ETOPO1` | `ETOPO1` |
| **2** | `ETOPO1` | `ETOPO1` |
| **3** | `ETOPO1` | `ETOPO1` |
| **4** | `ETOPO1` | `GMTED` |
| **5** | `ETOPO1` | `GMTED` |
| **6** | `ETOPO1` | `GMTED` |
| **7** | `ETOPO1` | `SRTM`, `NRCAN` in Canada, with `GMTED` in high latitudes above 60° |
| **8** | `ETOPO1` | `SRTM`, `NRCAN` in Canada, with `GMTED` in high latitudes above 60° |
| **9** | `ETOPO1` | `SRTM`, `NRCAN` in Canada, `EUDEM` in Europe, with `GMTED` in high latitudes above 60° |
| **10** | `ETOPO1`, `NED Topobathy` in California | `SRTM`, `data.gov.at` in Austria, `NRCAN` in Canada, `SRTM`, `NED/3DEP` 1/3 arcsec, `data.gov.uk` in United Kingdom, `INEGI` in Mexico, `ArcticDEM` in latitudes above 60°, `LINZ` in New Zealand, `Kartverket` in Norway |
| **11** | `ETOPO1`, `NED Topobathy` in California | `SRTM`, `data.gov.at` in Austria, `NRCAN` in Canada, `SRTM`, `NED/3DEP` 1/3 arcsec and 1/9 arcsec, `data.gov.uk` in United Kingdom, `INEGI` in Mexico, `ArcticDEM` in latitudes above 60°, `LINZ` in New Zealand, `Kartverket` in Norway |
| **12** | `ETOPO1`, `NED Topobathy` in California | `SRTM`, `data.gov.at` in Austria, `NRCAN` in Canada, `SRTM`, `NED/3DEP` 1/3 arcsec and 1/9 arcsec, `data.gov.uk` in United Kingdom, `INEGI` in Mexico, `ArcticDEM` in latitudes above 60°, `LINZ` in New Zealand, `Kartverket` in Norway |
| **13** | `ETOPO1`, `NED Topobathy` in California | `SRTM`, `data.gov.at` in Austria, `NRCAN` in Canada, `SRTM`, `NED/3DEP` 1/3 arcsec and 1/9 arcsec, `data.gov.uk` in United Kingdom, `INEGI` in Mexico, `ArcticDEM` in latitudes above 60°, `LINZ` in New Zealand, `Kartverket` in Norway |
| **14** | `ETOPO1`, `NED Topobathy` in California | `SRTM`, `data.gov.at` in Austria, `NRCAN` in Canada, `SRTM`, `NED/3DEP` 1/3 arcsec and 1/9 arcsec, `data.gov.uk` in United Kingdom, `INEGI` in Mexico, `ArcticDEM` in latitudes above 60°, `LINZ` in New Zealand, `Kartverket` in Norway |
| **15** | `ETOPO1`, `NED Topobathy` in California | `SRTM`, `data.gov.at` in Austria, `NRCAN` in Canada, `SRTM`, `NED/3DEP` 1/3 arcsec and 1/9 arcsec, `data.gov.uk` in United Kingdom, `INEGI` in Mexico, `ArcticDEM` in latitudes above 60°, `LINZ` in New Zealand, `Kartverket` in Norway |

> **📝 Note:**
> Information about data sources is provided [here](https://github.com/tilezen/joerd/blob/master/docs/data-sources.md).

<!---------------------------------------------->

## ⚖️ License

Elevatr is licensed under the **MIT License**. This means you are free to use, modify, and distribute this software. However, the software is provided “as is”, without warranty of any kind.

## 🙏 Acknowledgments

This package is inspired by the great [`elevatr`](https://github.com/USEPA/elevatr) package for the R language. It was this package that inspired me to create a similar package to ease access to this data for Python users.

<!---------------------------------------------->

<p align="right"><a href="#readme-top">back to top</a></p>
<!---------------------------------------------->

______________________________________________________________________

> GitHub [@titouanlegourrierec](https://github.com/titouanlegourrierec)  ·
> Email [titouanlegourrierec@icloud.com](mailto:titouanlegourrierec@icloud.com)
