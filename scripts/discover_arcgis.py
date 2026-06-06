# ╔══════════════════════════════════════╗
# ║  Ryan Wetzstein                      ║
# ║  ArcGIS Parcel Harvester             ║
# ║  June 2026                           ║
# ╚══════════════════════════════════════╝
"""
discover_arcgis.py — State GIS server discovery tool.

Searches Bing for a given state's public GIS and ArcGIS REST endpoints,
extracts any ArcGIS service URLs found in the results, and saves them to
a JSON file. Use this to find candidate state-specific server URLs before
adding them to scripts/config/states.json.

Usage:
    python scripts/discover_arcgis.py "South Dakota"
    python scripts/discover_arcgis.py "Montana"
    python scripts/discover_arcgis.py "Texas" --out data/texas_urls.json

Output:
    JSON file containing all unique ArcGIS URLs discovered (sorted).
    Default filename: arcgis_urls_<state_slug>.json
"""

import re
import sys
import json
import argparse
import requests
from pathlib import Path


# ── Search and extraction ──────────────────────────────────────────────────────

def build_search_terms(state_name):
    """
    Generate Bing search queries tailored to finding a state's GIS portals.

    Args:
        state_name: Full state name, e.g. "South Dakota" or "Montana".

    Returns:
        List of search query strings to submit to Bing.
    """
    return [
        f"{state_name} county GIS parcel viewer",
        f"{state_name} ArcGIS REST services",
        f"{state_name} open GIS data portal arcgis",
    ]


def search_bing(query):
    """
    Submit a query to Bing and return the raw HTML response text.

    Uses a basic browser User-Agent to avoid bot-detection blocks.
    Does not use the Bing API — scrapes the public search page.

    Args:
        query: Search query string.

    Returns:
        HTML string of the search results page, or empty string on failure.
    """
    try:
        r = requests.get(
            "https://www.bing.com/search",
            params={"q": query},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=30,
        )
        return r.text
    except Exception as e:
        print(f"  [WARN] Bing search failed for '{query}': {e}")
        return ""


def extract_arcgis_urls(html):
    """
    Extract ArcGIS REST service URLs from a block of HTML text.

    Matches four URL patterns typically found in GIS portal pages,
    Esri app configs, and JavaScript embedded in search results.

    Args:
        html: Raw HTML string to scan.

    Returns:
        Set of unique ArcGIS URL strings found in the HTML.
    """
    patterns = [
        r'https://[^"\']+/arcgis/rest/services[^"\']*',   # lowercase arcgis
        r'https://[^"\']+/ArcGIS/rest/services[^"\']*',   # mixed-case ArcGIS
        r'https://[^"\']+/MapServer(?:/\d+)?',             # MapServer (optional layer)
        r'https://[^"\']+/FeatureServer(?:/\d+)?',         # FeatureServer (optional layer)
    ]

    urls = set()
    for pattern in patterns:
        urls.update(re.findall(pattern, html))
    return urls


# ── Entry point ────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        prog="discover_arcgis.py",
        description="Search Bing for a state's ArcGIS GIS portals and extract service URLs.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
examples:
  python scripts/discover_arcgis.py "South Dakota"
  python scripts/discover_arcgis.py "Montana" --out data/mt_urls.json
  python scripts/discover_arcgis.py "Texas"

next steps:
  Review the output JSON, identify relevant server roots, and add them to:
  scripts/config/states.json → states.<ABBREV>.state_servers
        """,
    )
    parser.add_argument(
        "state",
        metavar="STATE",
        help='Full state name to search for, e.g. "South Dakota" or "Montana"',
    )
    parser.add_argument(
        "--out", "-o",
        metavar="FILE",
        help="Output JSON file path (default: arcgis_urls_<state>.json)",
    )
    args = parser.parse_args()

    state_name = args.state.strip()

    # Build default output filename from state name (lowercase, underscored)
    state_slug = state_name.lower().replace(" ", "_")
    out_file   = Path(args.out) if args.out else Path(f"arcgis_urls_{state_slug}.json")

    search_terms = build_search_terms(state_name)
    all_urls = set()

    print(f"\nSearching Bing for {state_name} GIS servers...\n")

    for term in search_terms:
        print(f"  Query: {term}")
        html = search_bing(term)
        found = extract_arcgis_urls(html)
        all_urls.update(found)
        print(f"    {len(found)} URLs extracted (running total: {len(all_urls)})")

    # Save results, sorted for readability
    out_file.parent.mkdir(parents=True, exist_ok=True)
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(sorted(all_urls), f, indent=2)

    print(f"\nDone. {len(all_urls)} unique URLs saved to: {out_file}")
    print("\nNext: review the URLs and add relevant server roots to")
    print(f"  scripts/config/states.json → states.<ABBREV>.state_servers")


if __name__ == "__main__":
    main()
