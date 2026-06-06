# ╔══════════════════════════════════════╗
# ║  Ryan Wetzstein                      ║
# ║  ArcGIS Parcel Harvester             ║
# ║  June 2026                           ║
# ╚══════════════════════════════════════╝
"""
merge.py — Post-harvest layer merger.

Concatenates all GeoPackage (.gpkg) files from a single data category
directory into one combined output file. Useful for producing a single
statewide parcel file from many county or service-level downloads.

Writes both a GeoPackage (.gpkg) for GIS use and a Shapefile (.shp) for
compatibility with older tools. Output goes to the harvester/outputs/ folder.

Usage:
    python scripts/merge.py --state SD
    python scripts/merge.py --state SD --category soils
    python scripts/merge.py --state TX --category boundaries --out outputs/tx_bounds
"""

import argparse
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd


def main():
    parser = argparse.ArgumentParser(
        prog="merge.py",
        description="Merge all .gpkg files in a data category directory into one combined file.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
examples:
  python scripts/merge.py --state SD
  python scripts/merge.py --state SD --category soils
  python scripts/merge.py --state TX --category boundaries
        """,
    )
    parser.add_argument(
        "--state", "-s",
        required=True,
        metavar="STATE",
        help="2-letter state abbreviation (e.g. SD, TX). Sets the input directory to data/<STATE>/.",
    )
    parser.add_argument(
        "--category", "-c",
        default="parcels",
        metavar="CATEGORY",
        help="Data category subfolder to merge (default: parcels).",
    )
    parser.add_argument(
        "--out", "-o",
        metavar="PATH",
        help=(
            "Output file base path without extension "
            "(default: outputs/<state>_<category>). "
            "Both .gpkg and .shp will be written."
        ),
    )
    args = parser.parse_args()

    abbrev   = args.state.upper()
    category = args.category

    # Input: all .gpkg files in data/<STATE>/<category>/
    input_dir = Path("data") / abbrev / category
    if not input_dir.exists():
        sys.exit(
            f"[ERROR] Input directory not found: {input_dir}\n"
            f"Run harvest.py --state {abbrev} first to populate it."
        )

    # Collect all GeoPackage files in the category directory
    files = sorted(input_dir.glob("*.gpkg"))
    if not files:
        sys.exit(f"[ERROR] No .gpkg files found in {input_dir}")

    # Output base path (no extension — we write both .gpkg and .shp)
    out_base = Path(args.out) if args.out else Path("outputs") / f"{abbrev.lower()}_{category}"
    out_base.parent.mkdir(parents=True, exist_ok=True)

    print(f"\nMerging {len(files)} file(s) from {input_dir} ...")

    gdfs = []
    for f in files:
        print(f"  Loading {f.name}")
        gdfs.append(gpd.read_file(f))

    if not gdfs:
        sys.exit("[ERROR] No data loaded.")

    # Concatenate all GeoDataFrames; preserve the CRS from the first file
    merged = gpd.GeoDataFrame(
        pd.concat(gdfs, ignore_index=True),
        crs=gdfs[0].crs,
    )

    print(f"\n{len(merged):,} total features after merge.")

    # Write GeoPackage (primary output — preserves geometry type and CRS)
    gpkg_out = out_base.with_suffix(".gpkg")
    merged.to_file(gpkg_out, driver="GPKG")
    print(f"  Saved: {gpkg_out}")

    # Write Shapefile (secondary output — for compatibility with older tools)
    # Note: Shapefile truncates field names to 10 chars and doesn't support
    # all geometry types — use the .gpkg for any serious GIS work.
    shp_out = out_base.with_suffix(".shp")
    merged.to_file(shp_out)
    print(f"  Saved: {shp_out}")

    print("\nDone.")


if __name__ == "__main__":
    main()
