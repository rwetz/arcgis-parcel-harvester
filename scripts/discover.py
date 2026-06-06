# ╔══════════════════════════════════════╗
# ║  Ryan Wetzstein                      ║
# ║  ArcGIS Parcel Harvester             ║
# ║  June 2026                           ║
# ╚══════════════════════════════════════╝
"""
discover.py — ArcGIS URL extractor for arbitrary web pages.

Fetches a web page and extracts any ArcGIS REST service URLs found in
the HTML source. Useful for pulling server endpoints from state GIS
portal pages, data catalog pages, or any page that links to ArcGIS
services. Companion to discover_arcgis.py, which searches for pages
first and then passes them to this function.

Usage (as a module):
    from discover import find_arcgis_urls
    urls = find_arcgis_urls("https://gis.example.gov/open-data")
"""

import requests
import re


def find_arcgis_urls(url):
    """
    Fetch a web page and return all ArcGIS REST service URLs found in its HTML.

    Searches for four URL patterns commonly used to reference ArcGIS layers:
      • MapServer URLs (including optional layer IDs)
      • FeatureServer URLs (including optional layer IDs)
      • Any /rest/services/ path (catches service root and folder URLs)

    Args:
        url: Full URL of the web page to fetch and scan.

    Returns:
        List of unique ArcGIS URL strings found in the page source.
        Returns an empty list if the page is unreachable or contains no matches.

    Example:
        >>> urls = find_arcgis_urls("https://gis.sd.gov/data")
        >>> print(urls[0])
        https://sdgis.sd.gov/arcgis1/rest/services/SD_All/Parcels/FeatureServer/0
    """
    try:
        html = requests.get(url, timeout=20).text
    except Exception:
        # Silently skip unreachable pages — caller can log if needed
        return []

    matches = set()

    # Patterns to find ArcGIS service URLs embedded in HTML attributes,
    # JavaScript variables, and JSON config blocks.
    patterns = [
        r'https://[^"]+/MapServer/\d+',        # MapServer with layer ID
        r'https://[^"]+/FeatureServer/\d+',    # FeatureServer with layer ID
        r'https://[^"]+/rest/services/[^"]+',  # Any REST services path
    ]

    for pattern in patterns:
        matches.update(re.findall(pattern, html))

    return list(matches)
