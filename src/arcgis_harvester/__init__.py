"""Harvest ArcGIS REST FeatureLayers for US farmland parcel research.

The package is organised as a small pipeline:

    config      resolve a state to its bounding box and server list
    client      one rate-limited, retrying HTTP session shared by everything
    catalog     walk an ArcGIS REST server and list its services and layers
    categorize  map a layer name onto one of the twelve target categories
    download    page a single FeatureLayer into a GeoDataFrame
    harvest     drive the pipeline, write GeoPackages, track resume state

Each stage is independently importable and testable; only ``download`` and
``merge`` require geopandas, so planning and discovery work without it.
"""

from arcgis_harvester._version import __version__
from arcgis_harvester.categorize import ALL_CATEGORIES, categorize
from arcgis_harvester.client import ArcGISClient, ArcGISError, HarvesterError

__all__ = [
    "ALL_CATEGORIES",
    "ArcGISClient",
    "ArcGISError",
    "HarvesterError",
    "__version__",
    "categorize",
]
