# ╔══════════════════════════════════════╗
# ║  Ryan Wetzstein                      ║
# ║  ArcGIS Parcel Harvester             ║
# ║  June 2026                           ║
# ╚══════════════════════════════════════╝
"""
enumerate_server.py — Recursive ArcGIS REST service enumerator.

Walks an ArcGIS REST endpoint, expands all sub-folders recursively,
and returns the full URL of every service found. Used by harvest.py
to build the complete list of candidate layers before filtering and
downloading begins.

ArcGIS REST folder structure (simplified):
    /rest/services
        /Folder1
            /ServiceA/FeatureServer
            /ServiceB/MapServer
        /ServiceC/FeatureServer   ← services can live at the root too
"""

import requests

# Browser-like headers prevent 403s on state GIS portals that block
# requests without a recognizable User-Agent. Also imported by
# download_arcgis.py and harvest.py.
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


def crawl_server(root, _base=None):
    """
    Recursively enumerate all services under an ArcGIS REST root URL.

    ArcGIS folder endpoints return service names that already include
    the folder prefix (e.g. "SD_All/Boundary_City"), so the full service
    URL must be built from the original server root (_base) rather than
    the current nested folder URL (root). The _base parameter is anchored
    on the first call and stays fixed through all recursive calls.

    Args:
        root:  URL to crawl — the server root on the first call, or a
               sub-folder URL on recursive calls.
        _base: Server root used to construct fully-qualified service URLs.
               Defaults to `root` on the initial (non-recursive) call.

    Returns:
        List of fully-qualified ArcGIS service URLs, e.g.:
            https://sdgis.sd.gov/.../SD_All/Boundary_City/FeatureServer

    Example:
        >>> urls = crawl_server("https://sdgis.sd.gov/arcgis1/rest/services")
        >>> print(urls[0])
        https://sdgis.sd.gov/arcgis1/rest/services/SD_All/Parcels/FeatureServer
    """
    # Anchor the base URL on the first (non-recursive) call so it doesn't
    # drift as we descend into sub-folders.
    if _base is None:
        _base = root

    try:
        r = requests.get(root, params={"f": "json"}, headers=HEADERS, timeout=30)
        data = r.json()
    except Exception as e:
        print(f"  Could not crawl {root}: {e}")
        return []

    services = []

    # Collect every service at this folder level.
    # Each service dict: {"name": "FolderName/ServiceName", "type": "FeatureServer"}
    # We build the URL from _base (the fixed root), not from root.
    for service in data.get("services", []):
        services.append(
            f"{_base}/{service['name']}/{service['type']}"
        )

    # Recurse into each sub-folder.
    # "Utilities" is an internal Esri management endpoint with no GIS data.
    for folder in data.get("folders", []):
        if folder.lower() in ("utilities",):
            continue
        folder_url = f"{root}/{folder}"
        services.extend(crawl_server(folder_url, _base=_base))

    return services
