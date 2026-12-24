# Copyright (c) 2025 Titouan Le Gourrierec
"""Configuration file for the Sphinx documentation builder."""

from datetime import datetime, timezone
from importlib.metadata import version as package_version


# -- Project information -----------------------------------------------------

author = "Titouan Le Gourrierec"
copyright = f"2025-{datetime.now(tz=timezone.utc).year}, Titouan Le Gourrierec"  # noqa: A001
project = "elevatr"

# The documentation is built from the installed package (``pip install .`` on Read the Docs).
release = package_version("elevatr")
version = ".".join(release.split(".")[:2])


# -- General configuration ---------------------------------------------------

extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.intersphinx",
    "sphinx.ext.napoleon",
    "sphinx_autodoc_typehints",
]

intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
    "numpy": ("https://numpy.org/doc/stable", None),
    "rasterio": ("https://rasterio.readthedocs.io/en/stable", None),
    "matplotlib": ("https://matplotlib.org/stable", None),
}

templates_path = ["_templates"]
exclude_patterns: list[str] = []


# -- Options for HTML output -------------------------------------------------

html_theme = "furo"
html_favicon = "_static/favicon.ico"
html_static_path = ["_static"]
html_show_sourcelink = False

# -- Options for autodoc -------------------------------------------------

autodoc_typehints = "description"
autodoc_member_order = "bysource"
autodoc_inherit_docstrings = False

# -- Options for napoleon -------------------------------------------------

napoleon_google_docstring = True
napoleon_numpy_docstring = False
