# ╔══════════════════════════════════════╗
# ║  Ryan Wetzstein                      ║
# ║  ArcGIS Parcel Harvester             ║
# ║  June 2026                           ║
# ╚══════════════════════════════════════╝
"""
find_parcels.py — ArcGIS layer parcel relevance checker.

Tests whether a given ArcGIS layer URL is likely to contain parcel or
property data by fetching its service metadata and scanning for parcel-
related keywords. Useful as a quick pre-filter when sifting through
large numbers of discovered layer URLs before deciding which to download.

Usage:
    from find_parcels import is_parcel_layer
    if is_parcel_layer("https://example.gov/.../FeatureServer/0"):
        print("Parcel layer — add to harvest list")
"""

import requests

# Keywords that indicate a layer contains parcel, tax, or property data.
# Matched case-insensitively against the full JSON metadata string returned
# by the ArcGIS REST API (includes layer name, field names, description, etc.).
PARCEL_KEYWORDS = [
    "parcel",     # direct parcel reference
    "parcels",    # plural form
    "tax",        # tax district or tax roll data
    "property",   # property data or property ID
    "ownership",  # ownership records
    "cadastre",   # cadastral (formal land registry term)
]


def is_parcel_layer(url):
    """
    Check if an ArcGIS layer URL likely contains parcel or property data.

    Fetches the layer's JSON metadata from the ArcGIS REST API and scans
    the full response text for any of the parcel keywords. A positive match
    doesn't guarantee useful data, but is a reliable signal for prioritizing
    layers worth downloading.

    Args:
        url: ArcGIS REST URL to a specific layer
             (e.g. https://example.gov/.../FeatureServer/0).

    Returns:
        True if any parcel keyword appears in the layer metadata.
        False if the layer is unreachable, returns invalid JSON, or
        contains no parcel-related terms.

    Example:
        >>> is_parcel_layer("https://sdgis.sd.gov/.../DOR_Parcels/FeatureServer/0")
        True
        >>> is_parcel_layer("https://sdgis.sd.gov/.../Wildlife_Habitat/FeatureServer/0")
        False
    """
    try:
        data = requests.get(
            url,
            params={"f": "json"},
            timeout=30,
        ).json()

        # Convert the entire metadata dict to a string for keyword scanning.
        # This catches matches in field names, layer descriptions, and service
        # names — not just the layer title.
        text = str(data).lower()

        return any(k in text for k in PARCEL_KEYWORDS)

    except Exception:
        # Unreachable or non-JSON response — treat as non-parcel
        return False
