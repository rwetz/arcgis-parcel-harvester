# ╔══════════════════════════════════════╗
# ║  Ryan Wetzstein                      ║
# ║  ArcGIS Parcel Harvester             ║
# ║  June 2026                           ║
# ╚══════════════════════════════════════╝
"""
Generalized GIS data harvester for any US state.

Harvests ArcGIS FeatureLayers relevant to farmland parcel research from:
  • State-specific GIS servers (configured in scripts/config/states.json)
  • National servers: NRCS (soils, easements, land use) + BLM (cadastral, lands, range)

Data categories collected:
  parcels, plss, boundaries, soils, agricultural, conservation,
  landcover, flood, hydro, schools, tribal, census

Usage:
    python scripts/harvest.py --state SD
    python scripts/harvest.py --state "South Dakota" --output data/custom/
    python scripts/harvest.py --state TX --yes
    python scripts/harvest.py --state CO --categories parcels plss boundaries
    python scripts/harvest.py --state MT --dry-run

Progress is saved per-state so runs are fully resumable.
To add state-specific servers for a new state, edit:
    scripts/config/states.json  →  states.<ABBREV>.state_servers
"""

import argparse
import json
import os
import sys
import textwrap
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(__file__))

from enumerate_server import crawl_server
from download_arcgis import download_layer, HEADERS
import requests

# ── Constants ──────────────────────────────────────────────────────────────────

CONFIG_FILE = Path(__file__).parent / "config" / "states.json"

# Services to skip entirely (URL substring match, case-insensitive).
# Irrelevant to parcel/farmland research.
SKIP_SERVICE_PATTERNS = [
    "SpeciesDistribution",   # 200+ wildlife habitat maps
    "ARCH_DOE",              # archaeological bridge/cemetery/structure surveys
    "ARCH_Historic",         # historic districts
    "DP54_Broadband",        # internet coverage maps
    "DOH_DOH",               # Dept of Health data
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
    "UndisturbedLands",      # potentially undisturbed lands
    "COAs_",                 # crucial habitat conservation opportunity areas
    "uploadLayer",           # test/temporary upload layer
    "SampleWorldCities",     # Esri sample data
]

ALL_CATEGORIES = {
    "parcels", "plss", "boundaries", "soils", "agricultural",
    "conservation", "landcover", "flood", "hydro", "schools",
    "tribal", "census",
}

# ── Config loading ─────────────────────────────────────────────────────────────

def load_states_config():
    if not CONFIG_FILE.exists():
        sys.exit(
            f"[ERROR] Config file not found: {CONFIG_FILE}\n"
            f"Expected at scripts/config/states.json"
        )
    with open(CONFIG_FILE, encoding="utf-8") as f:
        return json.load(f)


def resolve_state(states_config, state_input):
    """Resolve a state abbreviation or full name to its config dict."""
    state_input = state_input.strip()
    states = states_config["states"]

    # Exact abbreviation match (case-insensitive)
    key = state_input.upper()
    if key in states:
        return states[key]

    # Full name match (case-insensitive)
    for cfg in states.values():
        if cfg["name"].lower() == state_input.lower():
            return cfg

    # Partial name match
    matches = [cfg for cfg in states.values()
               if state_input.lower() in cfg["name"].lower()]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        names = ", ".join(m["name"] for m in matches)
        sys.exit(
            f"[ERROR] Ambiguous state '{state_input}'. Matches: {names}\n"
            f"Use the 2-letter abbreviation to be specific."
        )

    valid = ", ".join(sorted(states.keys()))
    sys.exit(
        f"[ERROR] Unknown state: '{state_input}'\n"
        f"Valid abbreviations: {valid}"
    )


def build_server_list(state_cfg, national_servers):
    """
    Return ordered list of server tuples:
        (crawl_root, server_base, label, bbox_str_or_None)
    Matches the format used in the original harvest_state.py SERVERS list.
    State-specific servers come first; national servers follow with bbox filter.
    """
    bbox = state_cfg["bbox"]
    bbox_str = f"{bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]}"

    servers = []
    for srv in state_cfg.get("state_servers", []):
        servers.append((
            srv["crawl_root"],
            srv.get("server_base"),   # None means same as crawl_root
            srv["label"],
            None,                     # state servers: always full coverage
        ))
    for srv in national_servers:
        servers.append((
            srv["crawl_root"],
            srv.get("server_base"),
            srv["label"],
            bbox_str if srv.get("bbox_filter", True) else None,
        ))
    return servers


# ── Progress tracking ──────────────────────────────────────────────────────────

def load_progress(progress_file):
    if progress_file.exists():
        return set(json.loads(progress_file.read_text(encoding="utf-8")))
    return set()


def save_progress(progress_file, done):
    progress_file.parent.mkdir(parents=True, exist_ok=True)
    progress_file.write_text(
        json.dumps(sorted(done), indent=2), encoding="utf-8"
    )


# ── Pre-run summary ────────────────────────────────────────────────────────────

def _wrap_items(items, prefix="    ", width=76):
    """Wrap a list of string items into lines that stay within width."""
    lines = []
    line = prefix
    for i, item in enumerate(items):
        chunk = item + (", " if i < len(items) - 1 else "")
        if len(line) + len(chunk) > width and line.strip():
            lines.append(line.rstrip(", "))
            line = prefix + chunk
        else:
            line += chunk
    if line.strip():
        lines.append(line)
    return "\n".join(lines)


def show_pre_run_summary(state_cfg, server_list, categories, output_dir,
                         progress_file, resumed_count, dry_run):
    abbrev = state_cfg["abbrev"]
    name   = state_cfg["name"]
    bbox   = state_cfg["bbox"]

    state_srvs    = [(cr, sb, lbl, bx) for cr, sb, lbl, bx in server_list if bx is None]
    national_srvs = [(cr, sb, lbl, bx) for cr, sb, lbl, bx in server_list if bx is not None]

    W    = 76
    BAR  = "─" * W
    DBAR = "═" * W

    print(f"\n{DBAR}")
    print(f"  GIS HARVEST RUN CONFIGURATION")
    print(DBAR)

    print(f"\n  STATE")
    print(f"    {name} ({abbrev})")
    print(f"    Bounding box (WGS84):  W {bbox[0]}  S {bbox[1]}  E {bbox[2]}  N {bbox[3]}")

    print(f"\n  SERVERS  ({len(server_list)} total)")
    if state_srvs:
        print(f"    State-specific (no geographic filter):")
        for crawl_root, _, label, _ in state_srvs:
            print(f"      • {label:<16} {crawl_root}")
    if national_srvs:
        print(f"    National — filtered to {abbrev} bounding box:")
        for crawl_root, _, label, _ in national_srvs:
            print(f"      • {label:<16} {crawl_root}")
    if not state_srvs:
        print(f"    NOTE: No state-specific servers configured for {abbrev}.")
        print(f"    Only national servers (NRCS / BLM) will be queried.")
        print(f"    Add servers in: scripts/config/states.json → states.{abbrev}.state_servers")

    print(f"\n  DATA CATEGORIES  ({len(categories)} of {len(ALL_CATEGORIES)})")
    print(_wrap_items(sorted(categories)))
    if categories != ALL_CATEGORIES:
        print(f"    Skipping: {', '.join(sorted(ALL_CATEGORIES - categories))}")

    print(f"\n  OUTPUT")
    print(f"    Root directory:   {output_dir}/")
    print(f"    Category dirs:    {output_dir}/<category>/  (one per category above)")
    print(f"    File format:      GeoPackage (.gpkg), CRS EPSG:4326")
    print(f"    Progress file:    {progress_file}")
    if resumed_count > 0:
        print(f"    Resume mode:      YES — {resumed_count} layer URLs already completed, skipping")
    else:
        print(f"    Resume mode:      NO — starting fresh")

    skip_preview = ", ".join(SKIP_SERVICE_PATTERNS[:5]) + f" ... ({len(SKIP_SERVICE_PATTERNS)} total)"
    print(f"\n  SKIP FILTERS")
    print(f"    Services whose URLs contain any of:")
    print(f"      {skip_preview}")

    if dry_run:
        print(f"\n  MODE")
        print(f"    DRY RUN — services enumerated but no files written")

    print(f"\n{BAR}")


# ── Harvest logic ──────────────────────────────────────────────────────────────

def get_queryable_layers(service_url):
    """Return list of (layer_id, layer_name) for FeatureLayer entries only."""
    try:
        data = requests.get(
            service_url, params={"f": "json"}, headers=HEADERS, timeout=30
        ).json()
    except Exception as e:
        print(f"  [WARN] Could not inspect {service_url}: {e}")
        return []
    return [
        (lyr["id"], lyr["name"])
        for lyr in data.get("layers", [])
        if lyr.get("type") == "Feature Layer"
    ]


def safe_name(s):
    for ch in r' /\:*?"<>|':
        s = s.replace(ch, "_")
    return s


def should_skip(service_url):
    url_lower = service_url.lower()
    return any(pat.lower() in url_lower for pat in SKIP_SERVICE_PATTERNS)


def run_harvest(state_cfg, server_list, categories, output_dir, progress_file,
                dry_run=False):
    from categorize import categorize

    output_dir = Path(output_dir)
    for cat in categories | {"other"}:
        (output_dir / cat).mkdir(parents=True, exist_ok=True)

    done = load_progress(progress_file)
    total_saved   = 0
    all_services  = []
    skipped_svc   = 0

    # ── Enumerate all services ─────────────────────────────────────────────────
    for crawl_root, server_base, label, bbox in server_list:
        print(f"\nEnumerating [{label}] {crawl_root} ...")
        try:
            found = crawl_server(crawl_root, _base=server_base)
            kept  = [svc for svc in found if not should_skip(svc)]
            skipped_svc += len(found) - len(kept)
            print(f"  {len(kept)} services ({len(found) - len(kept)} skipped as irrelevant)")
            for svc in kept:
                all_services.append((svc, bbox))
        except Exception as e:
            print(f"  [SKIP] Unreachable: {e}")

    print(f"\n{len(all_services)} relevant service endpoints "
          f"({skipped_svc} irrelevant services skipped)\n")

    # ── Download layers ────────────────────────────────────────────────────────
    for service_url, bbox in all_services:
        service_slug = service_url.split("/services/")[-1].replace("/", "_")
        layers = get_queryable_layers(service_url)
        if not layers:
            continue

        for layer_id, layer_name in layers:
            layer_url = f"{service_url}/{layer_id}"
            if layer_url in done:
                continue

            display   = f"{service_slug} / {layer_name}"
            category  = categorize(service_slug + " " + layer_name)

            # Skip uncategorized layers (retry is possible if categorizer improves)
            if category not in categories:
                continue

            outfile = (
                output_dir / category
                / f"{safe_name(service_slug)}_{layer_id}_{safe_name(layer_name)}.gpkg"
            )

            if outfile.exists():
                done.add(layer_url)
                save_progress(progress_file, done)
                print(f"[skip-exists]  {display}")
                continue

            print(f"[{category}]  {display}", flush=True)

            if dry_run:
                print(f"  -> [DRY RUN] {outfile}")
                total_saved += 1
                continue

            try:
                gdf = download_layer(layer_url, bbox=bbox)
                if gdf is None or len(gdf) == 0:
                    print(f"  -> empty, skipping")
                    done.add(layer_url)
                    save_progress(progress_file, done)
                    continue
                gdf.to_file(outfile, driver="GPKG")
                print(f"  -> {len(gdf):,} features  ->  {outfile}", flush=True)
                total_saved += 1
                done.add(layer_url)
                save_progress(progress_file, done)
            except Exception as e:
                print(f"  [ERROR] {e}", flush=True)

    print(f"\nDone. {total_saved} layers saved.")


# ── Entry point ────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        prog="harvest.py",
        description=textwrap.dedent("""\
            Generalized GIS data harvester for any US state.
            Scrapes ArcGIS FeatureLayers from state and national servers.
        """),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent(f"""\
            data categories:
              {', '.join(sorted(ALL_CATEGORIES))}

            examples:
              python scripts/harvest.py --state SD
              python scripts/harvest.py --state "South Dakota" --output data/sd-custom/
              python scripts/harvest.py --state TX --yes
              python scripts/harvest.py --state CO --categories parcels plss boundaries
              python scripts/harvest.py --state MT --dry-run

            to add state-specific GIS servers for a new state:
              edit scripts/config/states.json → states.<ABBREV>.state_servers
        """),
    )
    parser.add_argument(
        "--state", "-s",
        required=True,
        metavar="STATE",
        help="2-letter abbreviation (e.g. SD) or full name (e.g. 'South Dakota')",
    )
    parser.add_argument(
        "--output", "-o",
        metavar="DIR",
        help="Root output directory (default: data/<STATE>/)",
    )
    parser.add_argument(
        "--categories", "-c",
        nargs="+",
        metavar="CAT",
        help=(
            f"Limit to specific categories (default: all {len(ALL_CATEGORIES)}). "
            f"Choices: {', '.join(sorted(ALL_CATEGORIES))}"
        ),
    )
    parser.add_argument(
        "--yes", "-y",
        action="store_true",
        help="Skip confirmation prompt and start immediately",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Enumerate services and show what would be downloaded; write nothing",
    )

    args = parser.parse_args()

    states_config = load_states_config()
    state_cfg     = resolve_state(states_config, args.state)
    abbrev        = state_cfg["abbrev"]

    # Validate and resolve categories
    if args.categories:
        unknown = set(args.categories) - ALL_CATEGORIES
        if unknown:
            sys.exit(
                f"[ERROR] Unknown categories: {', '.join(sorted(unknown))}\n"
                f"Valid choices: {', '.join(sorted(ALL_CATEGORIES))}"
            )
        categories = set(args.categories)
    else:
        categories = ALL_CATEGORIES

    # Resolve output paths
    output_dir    = Path(args.output) if args.output else Path("data") / abbrev
    progress_file = output_dir / "progress.json"

    # Build server list
    server_list = build_server_list(state_cfg, states_config["national_servers"])

    # Load existing progress
    existing = load_progress(progress_file)

    # Show summary and confirm
    show_pre_run_summary(
        state_cfg, server_list, categories,
        output_dir, progress_file, len(existing), args.dry_run,
    )

    if not args.yes:
        try:
            answer = input("\n  Start harvest? [y/N]: ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print("\nCancelled.")
            sys.exit(0)
        if answer not in ("y", "yes"):
            print("Harvest cancelled.")
            sys.exit(0)
        print()

    run_harvest(
        state_cfg, server_list, categories,
        output_dir, progress_file, dry_run=args.dry_run,
    )


if __name__ == "__main__":
    main()
