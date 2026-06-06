# ╔══════════════════════════════════════╗
# ║  Ryan Wetzstein                      ║
# ║  ArcGIS Parcel Harvester             ║
# ║  June 2026                           ║
# ╚══════════════════════════════════════╝
"""
DEPRECATED — use harvest.py instead.

This script now redirects to the generalized harvester:
    python scripts/harvest.py --state SD [--output data/SD/] [--yes]

harvest_state.py is kept for backward compatibility only. It will be
removed in a future cleanup. Output now defaults to data/SD/ instead
of data/ so runs from harvest.py don't collide with the existing data/.
To point harvest.py at the original flat data/ directory, run:
    python scripts/harvest.py --state SD --output data/
"""

import sys
import os
import subprocess
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

# ── Redirect to the generalized harvester ─────────────────────────────────────
print(
    "\n[NOTICE] harvest_state.py is deprecated.\n"
    "Redirecting to: python scripts/harvest.py --state SD\n"
    "Output will go to data/SD/ by default.\n"
    "To use the original data/ directory: --output data/\n"
)
_this_dir = Path(__file__).parent
_new_script = _this_dir / "harvest.py"
result = subprocess.run([sys.executable, str(_new_script), "--state", "SD"] + sys.argv[1:])
sys.exit(result.returncode)
# ── Everything below is kept for reference only ───────────────────────────────

import requests
import json
from enumerate_server import crawl_server
from download_arcgis import download_layer
from categorize import categorize
from download_arcgis import HEADERS

# South Dakota bounding box (WGS84) — used to filter national servers
SD_BBOX = "-104.06,42.48,-96.44,45.94"

# Each entry: (crawl_root, server_base, label, bbox)
#   crawl_root  — URL to start enumerating (may be a sub-folder)
#   server_base — root used to build full service URLs (None = same as crawl_root)
#   label       — short name for progress output
#   bbox        — geographic filter string, or None for SD-only servers
SERVERS = [
    # ── SD state GIS (SD-only data, no bbox needed) ──────────────────────────
    (
        "https://sdgis.sd.gov/arcgis1/rest/services",
        None, "SD-GIS", None,
    ),
    (
        "https://ert.gfp.sd.gov/arcgis/rest/services",
        None, "SD-GFP", None,
    ),
    # SD hosted feature services: DOR parcel/tax, PLSS, conservation
    # districts, school districts, rural water, safety of dams (63 services)
    (
        "https://sdgis.sd.gov/host/rest/services/Hosted",
        "https://sdgis.sd.gov/host/rest/services",
        "SD-Hosted", None,
    ),

    # ── NRCS (national, filter to SD) ────────────────────────────────────────
    (
        "https://nrcsgeoservices.sc.egov.usda.gov/arcgis/rest/services/soils",
        "https://nrcsgeoservices.sc.egov.usda.gov/arcgis/rest/services",
        "NRCS-Soils", SD_BBOX,
    ),
    (
        "https://nrcsgeoservices.sc.egov.usda.gov/arcgis/rest/services/easements",
        "https://nrcsgeoservices.sc.egov.usda.gov/arcgis/rest/services",
        "NRCS-Easements", SD_BBOX,
    ),
    (
        "https://nrcsgeoservices.sc.egov.usda.gov/arcgis/rest/services/land_use_land_cover",
        "https://nrcsgeoservices.sc.egov.usda.gov/arcgis/rest/services",
        "NRCS-LandUse", SD_BBOX,
    ),

    # ── BLM (national, filter to SD) ─────────────────────────────────────────
    (
        "https://gis.blm.gov/arcgis/rest/services/Cadastral",
        "https://gis.blm.gov/arcgis/rest/services",
        "BLM-Cadastral", SD_BBOX,
    ),
    (
        "https://gis.blm.gov/arcgis/rest/services/lands",
        "https://gis.blm.gov/arcgis/rest/services",
        "BLM-Lands", SD_BBOX,
    ),
    (
        "https://gis.blm.gov/arcgis/rest/services/range",
        "https://gis.blm.gov/arcgis/rest/services",
        "BLM-Range", SD_BBOX,
    ),
]

# ── Services to skip entirely (URL substring match, case-insensitive) ─────────
# These are irrelevant to parcel/farmland research: wildlife, archaeology,
# broadband, health, utilities, recreation, and sample/test data.
SKIP_SERVICE_PATTERNS = [
    "SpeciesDistribution",   # 200+ wildlife habitat maps
    "ARCH_DOE",              # archaeological bridge/cemetery/structure surveys
    "ARCH_Historic",         # historic districts
    "DP54_Broadband",        # internet coverage maps
    "DOH_DOH",               # Dept of Health blood lead levels
    "PUC_PUC",               # utilities commission reference lines
    "RecreationalTrails",    # hiking/biking trails
    "BoatRamps",             # boat access points
    "GPCH_",                 # greater prairie chicken habitat
    "SageGrouse",            # sage grouse habitat
    "WhoopingCrane",         # crane migration corridor
    "AISInfested",           # aquatic invasive species
    "BeneficialUse",         # water quality beneficial use designations
    "ImpairedWater",         # impaired waterways (EPA 303d list)
    "TownshipLevelEOs",      # township-level wildlife element occurrences
    "STGR_",                 # sharp-tailed grouse habitat
    "UndisturbedLands",      # potentially undisturbed lands (not parcel-relevant)
    "COAs_",                 # crucial habitat conservation opportunity areas
    "uploadLayer",           # test/temporary upload layer
    "SampleWorldCities",     # Esri sample data
]

# ── Only save layers in these categories (skip "other") ───────────────────────
# Maps to the four parcel data sections:
#   Section 1 (Spatial)    : parcels, plss, boundaries, census
#   Section 2-3 (Owner/Tax): parcels
#   Section 4 (Land Use)   : soils, agricultural, conservation, landcover,
#                            flood, hydro, schools, tribal
WANTED_CATEGORIES = {
    "parcels", "plss", "boundaries", "soils", "agricultural",
    "conservation", "landcover", "flood", "hydro", "schools",
    "tribal", "census",
}

DATA_DIRS = [
    "data/parcels",       "data/plss",          "data/boundaries",
    "data/census",        "data/hydro",          "data/flood",
    "data/schools",       "data/tribal",         "data/landcover",
    "data/soils",         "data/agricultural",   "data/conservation",
    "data/other",
]

PROGRESS_FILE = Path("data/state_progress.json")


def setup_dirs():
    for d in DATA_DIRS:
        Path(d).mkdir(parents=True, exist_ok=True)


def load_progress():
    if PROGRESS_FILE.exists():
        return set(json.loads(PROGRESS_FILE.read_text()))
    return set()


def save_progress(done: set):
    PROGRESS_FILE.write_text(json.dumps(sorted(done), indent=2))


def get_queryable_layers(service_url):
    try:
        data = requests.get(service_url, params={"f": "json"}, headers=HEADERS, timeout=30).json()
    except Exception as e:
        print(f"  Could not inspect {service_url}: {e}")
        return []

    layers = []
    for layer in data.get("layers", []):
        if layer.get("type") == "Feature Layer":  # skip Tables — no geometry
            layers.append((layer["id"], layer["name"]))
    return layers


def safe_name(s):
    for ch in r' /\:*?"<>|':
        s = s.replace(ch, "_")
    return s


def should_skip_service(service_url):
    url_lower = service_url.lower()
    return any(pat.lower() in url_lower for pat in SKIP_SERVICE_PATTERNS)


def main():
    setup_dirs()
    done = load_progress()

    all_services = []  # list of (service_url, bbox)
    skipped_services = 0

    for crawl_root, server_base, label, bbox in SERVERS:
        print(f"Enumerating [{label}] {crawl_root} ...")
        try:
            found = crawl_server(crawl_root, _base=server_base)
            kept = [svc for svc in found if not should_skip_service(svc)]
            skipped = len(found) - len(kept)
            skipped_services += skipped
            print(f"  {len(kept)} services ({skipped} skipped as irrelevant)")
            for svc in kept:
                all_services.append((svc, bbox))
        except Exception as e:
            print(f"  SKIP (unreachable): {e}")

    print(f"\n{len(all_services)} relevant service endpoints "
          f"({skipped_services} irrelevant services skipped)\n")

    total_saved = 0

    for service_url, bbox in all_services:
        service_slug = service_url.split("/services/")[-1].replace("/", "_")
        layers = get_queryable_layers(service_url)

        if not layers:
            continue

        for layer_id, layer_name in layers:
            layer_url = f"{service_url}/{layer_id}"

            if layer_url in done:
                continue

            label = f"{service_slug} / {layer_name}"
            category = categorize(service_slug + " " + layer_name)

            # Skip layers that don't fit our four target categories
            # (do NOT mark as done — if we improve the categorizer we want to retry)
            if category not in WANTED_CATEGORIES:
                continue

            outfile = (
                Path(f"data/{category}")
                / f"{safe_name(service_slug)}_{layer_id}_{safe_name(layer_name)}.gpkg"
            )

            if outfile.exists():
                done.add(layer_url)
                save_progress(done)
                print(f"[skip-exists]  {label}")
                continue

            print(f"[{category}]  {label}", flush=True)

            try:
                gdf = download_layer(layer_url, bbox=bbox)

                if gdf is None or len(gdf) == 0:
                    print(f"  -> empty, skipping")
                    done.add(layer_url)
                    save_progress(done)
                    continue

                gdf.to_file(outfile, driver="GPKG")
                print(f"  -> {len(gdf):,} features  ->  {outfile}", flush=True)
                total_saved += 1
                done.add(layer_url)
                save_progress(done)

            except Exception as e:
                print(f"  ERROR: {e}", flush=True)

    print(f"\nDone. {total_saved} layers saved.")


if __name__ == "__main__":
    main()
