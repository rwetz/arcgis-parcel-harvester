# ╔══════════════════════════════════════╗
# ║  Ryan Wetzstein                      ║
# ║  ArcGIS Parcel Harvester             ║
# ║  June 2026                           ║
# ╚══════════════════════════════════════╝
"""
download_arcgis.py — ArcGIS FeatureLayer downloader.

Fetches all features from a single ArcGIS REST FeatureLayer, handling
pagination (objectId batching) and transient failures (retries with
exponential backoff). Returns a GeoDataFrame in EPSG:4326 (WGS84).

Called by harvest.py for every layer that passes the category filter.
"""

import time
import requests
import geopandas as gpd
import pandas as pd

# ── Request configuration ──────────────────────────────────────────────────────

# Features to request per API call. ArcGIS servers cap responses at
# 1000–2000 rows; 250 is conservative and avoids timeouts on layers
# with large attribute payloads or slow servers.
BATCH_SIZE = 250

# How many times to retry a failed batch before giving up and moving on.
MAX_RETRIES = 3

# Browser-like headers prevent 403s on state GIS portals that block
# requests without a recognizable User-Agent. The NRCS server also
# checks the Referer header, so we spoof that too.
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "Referer": "https://www.nrcs.usda.gov/",
}


# ── Functions ──────────────────────────────────────────────────────────────────

def get_ids(layer_url, bbox=None):
    """
    Fetch the list of objectIds from an ArcGIS FeatureLayer.

    Requests IDs only (no geometry, no attributes) for speed. When a
    bounding box is supplied, only features that spatially intersect
    the box are included — this is the primary mechanism for limiting
    national layers (NRCS, BLM) to a single state's extent.

    Args:
        layer_url: Full ArcGIS REST URL to the layer
                   (e.g. https://example.gov/.../FeatureServer/0).
        bbox:      Optional spatial filter as "minX,minY,maxX,maxY" in
                   WGS84. Pass None to fetch all features globally.

    Returns:
        List of integer objectIds, or an empty list if the layer does
        not support queries (e.g. cached tile layers).
    """
    params = {
        "where": "1=1",           # match every feature
        "returnIdsOnly": "true",  # skip attributes; IDs are all we need here
        "f": "json",
    }
    if bbox:
        # Spatial envelope filter — restricts results to the state bbox
        # so we don't pull the entire country from national servers.
        params["geometry"] = bbox
        params["geometryType"] = "esriGeometryEnvelope"
        params["spatialRel"] = "esriSpatialRelIntersects"
        params["inSR"] = "4326"   # coordinate system of the bbox string
    try:
        r = requests.get(
            f"{layer_url}/query", params=params, headers=HEADERS, timeout=60
        )
        data = r.json()
        # ArcGIS servers return IDs under either key depending on version
        return data.get("objectIds") or data.get("ids") or []
    except Exception:
        return []  # layer doesn't support queries; caller will skip it


def fetch_batch(layer_url, batch):
    """
    Fetch a single page of features by objectId and return raw GeoJSON dicts.

    Retries up to MAX_RETRIES times with linear backoff on any exception.
    Raises on the final attempt so harvest.py can log the error and move on.

    Args:
        layer_url: Full ArcGIS REST URL to the layer.
        batch:     List of integer objectIds to retrieve in this request.

    Returns:
        List of GeoJSON feature dicts (may be empty).
    """
    for attempt in range(MAX_RETRIES):
        try:
            resp = requests.get(
                f"{layer_url}/query",
                headers=HEADERS,
                params={
                    "objectIds": ",".join(map(str, batch)),
                    "outFields": "*",          # all attribute columns
                    "returnGeometry": "true",  # include geometry
                    "outSR": "4326",           # reproject to WGS84 if needed
                    "f": "geojson",            # GeoJSON → easiest to parse
                },
                timeout=120,
            )
            return resp.json().get("features", [])
        except Exception:
            if attempt < MAX_RETRIES - 1:
                # Back off 5s, 10s, 15s between retries
                time.sleep(5 * (attempt + 1))
            else:
                raise  # re-raise on final attempt


def download_layer(layer_url, bbox=None):
    """
    Download all features from an ArcGIS FeatureLayer and return a
    GeoDataFrame in EPSG:4326.

    Workflow:
        1. Fetch all objectIds (with optional spatial filter).
        2. Chunk the IDs into batches of BATCH_SIZE.
        3. Fetch each batch and convert to a GeoDataFrame.
        4. Concatenate all batches into one output GeoDataFrame.

    Progress is logged to stdout on layers with more than 5,000 features.

    Args:
        layer_url: Full ArcGIS REST URL to the layer.
        bbox:      Optional bounding box to spatially limit results.

    Returns:
        GeoDataFrame (EPSG:4326), or None if the layer has no features
        or does not support queries.
    """
    # Step 1: get the full objectId list (respects bbox if provided)
    ids = get_ids(layer_url, bbox=bbox)
    if not ids:
        return None

    batches = []
    total = len(ids)

    # Step 2 & 3: page through IDs and build a list of GeoDataFrames
    for i in range(0, total, BATCH_SIZE):
        batch = ids[i : i + BATCH_SIZE]
        features = fetch_batch(layer_url, batch)
        if features:
            batches.append(gpd.GeoDataFrame.from_features(features, crs="EPSG:4326"))
        # Log progress for large layers so the terminal doesn't look frozen
        if total > 5000 and i % 5000 == 0 and i > 0:
            print(f"    {i:,}/{total:,} ids fetched...", flush=True)

    if not batches:
        return None

    # Step 4: merge all batch frames into a single GeoDataFrame
    return gpd.GeoDataFrame(pd.concat(batches, ignore_index=True), crs="EPSG:4326")
