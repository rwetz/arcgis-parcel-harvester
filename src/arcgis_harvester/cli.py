"""Command line interface.

Four subcommands, one for each thing you actually do with this tool:

    states    see which states are configured and what servers they have
    probe     inspect an unfamiliar ArcGIS server before committing to a harvest
    harvest   download a state's layers
    merge     combine the harvested files for one category

The heavyweight imports (geopandas and its GDAL bindings, roughly a second of
startup) happen inside the handlers that need them, so ``states``, ``probe``, and
``harvest --dry-run`` stay instant.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from arcgis_harvester._version import __version__
from arcgis_harvester.categorize import ALL_CATEGORIES, CATEGORY_DESCRIPTIONS
from arcgis_harvester.client import (
    DEFAULT_BATCH_SIZE,
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_RATE_LIMIT,
    DEFAULT_TIMEOUT,
    DEFAULT_WORKERS,
    ArcGISClient,
    HarvesterError,
)
from arcgis_harvester.config import load_config, resolve_state

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_INTERRUPTED = 130  # conventional shell code for SIGINT

_RULE = "-" * 74


def _configure_logging(verbosity: int, quiet: bool) -> None:
    """Map -v/-q onto log levels.

    Messages go to stderr so that stdout stays reserved for the summaries and
    listings a caller might reasonably pipe somewhere.
    """
    level = logging.WARNING if quiet else (logging.DEBUG if verbosity else logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(message)s" if not verbosity else "%(levelname)-7s %(name)s: %(message)s",
        stream=sys.stderr,
    )


def _client(args: argparse.Namespace) -> ArcGISClient:
    """Build the shared HTTP client from the common network flags."""
    return ArcGISClient(
        rate_limit=args.rate_limit,
        timeout=args.timeout,
        max_attempts=args.max_attempts,
        # One spare connection above the worker count so the layer-metadata
        # request never has to evict a batch connection from the pool.
        pool_size=max(4, args.workers + 2),
    )


# -- states ----------------------------------------------------------------


def cmd_states(args: argparse.Namespace) -> int:
    states = load_config(args.config)

    if args.state:
        spec = resolve_state(states, args.state)
        print(f"{spec.name} ({spec.abbrev})")
        print(f"  bounding box   {spec.bbox_str}")
        print(f"  state servers  {len(spec.state_servers)}")
        for server in spec.state_servers:
            print(f"    {server.label:<16} {server.crawl_root}")
            if server.description:
                print(f"    {'':<16} {server.description}")
        print(f"  national servers  {len(spec.national_servers)}")
        for server in spec.national_servers:
            print(f"    {server.label:<16} {server.crawl_root}")
        return EXIT_OK

    configured = [spec for spec in states.values() if spec.state_servers]
    print(f"{len(states)} states configured, {len(configured)} with state-run GIS servers.\n")
    print(f"{'ABBR':<6}{'STATE':<24}{'STATE SERVERS':<15}BOUNDING BOX")
    for spec in sorted(states.values(), key=lambda s: s.abbrev):
        count = len(spec.state_servers)
        marker = str(count) if count else "-"
        print(f"{spec.abbrev:<6}{spec.name:<24}{marker:<15}{spec.bbox_str}")
    print(
        "\nStates without a state-run server are still harvestable: the national "
        "\nNRCS and BLM servers are queried for every state, clipped to its bounding box."
    )
    return EXIT_OK


# -- probe -----------------------------------------------------------------


def cmd_probe(args: argparse.Namespace) -> int:
    """Enumerate an arbitrary ArcGIS server and report what it holds.

    Answers the question you have before adding a server to ``states.json``: is
    it reachable, how much is on it, and is any of it parcel data.
    """
    from arcgis_harvester.catalog import crawl_services, list_layers, looks_like_parcel_layer
    from arcgis_harvester.categorize import categorize

    with _client(args) as client:
        print(f"Probing {args.url}\n")
        services = crawl_services(client, args.url, base=args.base)
        print(f"{len(services)} queryable services found.")
        if not services:
            return EXIT_OK

        inspect = services[: args.limit]
        if len(inspect) < len(services):
            print(f"Inspecting the first {len(inspect)}; raise --limit to see more.\n")
        else:
            print()

        by_category: dict[str, int] = {}
        parcel_candidates: list[str] = []
        layer_count = 0

        for service_url in inspect:
            for layer in list_layers(client, service_url):
                layer_count += 1
                category = categorize(f"{layer.service_slug} {layer.name}")
                by_category[category] = by_category.get(category, 0) + 1
                if category == "parcels" and len(parcel_candidates) < 15:
                    parcel_candidates.append(f"{layer.service_slug} / {layer.name}")

        print(f"{layer_count} feature layers across {len(inspect)} services.\n")
        print(f"{'CATEGORY':<16}LAYERS")
        for category, count in sorted(by_category.items(), key=lambda kv: (-kv[1], kv[0])):
            print(f"{category:<16}{count}")

        if parcel_candidates:
            print("\nParcel layers:")
            for candidate in parcel_candidates:
                print(f"  {candidate}")
        elif args.check_parcels and inspect:
            layers = list_layers(client, inspect[0])
            if layers and looks_like_parcel_layer(client, layers[0].url):
                print(
                    "\nNo layer name matched 'parcels', but layer metadata mentions ownership "
                    "fields. Worth a closer look."
                )
    return EXIT_OK


# -- harvest ---------------------------------------------------------------


def _print_plan(spec, categories, output_dir, progress, tasks, args) -> None:
    """Print the pre-run summary that the confirmation prompt refers to."""
    print(f"\n{_RULE}")
    print(f"  HARVEST PLAN: {spec.name} ({spec.abbrev})")
    print(_RULE)

    print("\n  AREA")
    min_lon, min_lat, max_lon, max_lat = spec.bbox
    print(f"    Bounding box (WGS84)   W {min_lon}  S {min_lat}  E {max_lon}  N {max_lat}")

    print(f"\n  SERVERS ({len(spec.servers)})")
    for server in spec.servers:
        scope = "bbox-clipped" if server.bbox_filter else "full coverage"
        print(f"    {server.label:<16}{scope:<15}{server.crawl_root}")
    if not spec.state_servers:
        print(f"\n    No state-run server is configured for {spec.abbrev}; only the national")
        print("    NRCS and BLM servers will be queried. Add one under")
        print(f"    states.{spec.abbrev}.state_servers in the config to widen coverage.")

    print(f"\n  CATEGORIES ({len(categories)} of {len(ALL_CATEGORIES)})")
    for category in sorted(categories):
        print(f"    {category:<16}{CATEGORY_DESCRIPTIONS[category]}")
    if skipped := sorted(ALL_CATEGORIES - set(categories)):
        print(f"    excluded: {', '.join(skipped)}")

    print("\n  OUTPUT")
    print(f"    Directory        {output_dir}/<category>/")
    print("    Format           GeoPackage (.gpkg), EPSG:4326")
    print(f"    Resume file      {progress.path}")
    print(f"    Already done     {len(progress)} layers")

    print("\n  NETWORK")
    print(f"    Rate limit       {args.rate_limit}s between requests per host")
    print(f"    Batch size       up to {args.batch_size} features per request")
    print(f"    Workers          {args.workers} concurrent requests per layer")
    print(f"    Retries          {args.max_attempts} attempts, exponential backoff")

    by_category: dict[str, int] = {}
    for task in tasks:
        by_category[task.category] = by_category.get(task.category, 0) + 1

    print(f"\n  QUEUED  {len(tasks)} layers")
    for category, count in sorted(by_category.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"    {category:<16}{count}")
    print(f"\n{_RULE}")


def cmd_harvest(args: argparse.Namespace) -> int:
    from arcgis_harvester.harvest import (
        DEFAULT_SKIP_PATTERNS,
        HarvestStats,
        Progress,
        category_dirs,
        plan_harvest,
        run_harvest,
    )

    states = load_config(args.config)
    spec = resolve_state(states, args.state)

    categories = frozenset(args.categories) if args.categories else ALL_CATEGORIES
    if unknown := sorted(categories - ALL_CATEGORIES):
        raise HarvesterError(
            f"unknown categories: {', '.join(unknown)}. Valid: {', '.join(sorted(ALL_CATEGORIES))}"
        )

    output_dir = Path(args.output) if args.output else Path("data") / spec.abbrev
    progress = Progress(output_dir / "progress.json")
    skip_patterns = DEFAULT_SKIP_PATTERNS + tuple(args.skip_pattern or ())
    stats = HarvestStats()

    with _client(args) as client:
        tasks = plan_harvest(
            client,
            spec,
            categories=categories,
            output_dir=output_dir,
            progress=progress,
            skip_patterns=skip_patterns,
            stats=stats,
        )
        if args.limit:
            tasks = tasks[: args.limit]

        _print_plan(spec, categories, output_dir, progress, tasks, args)

        if not tasks:
            print("\nNothing to download. Every matching layer is already recorded as done.")
            return EXIT_OK

        if args.dry_run:
            print("\nDry run: no files written. Sample of what would be downloaded:")
            for task in tasks[:20]:
                print(f"  {task.output_path}")
            if len(tasks) > 20:
                print(f"  ... and {len(tasks) - 20} more")
            return EXIT_OK

        if not args.yes and not _confirm():
            print("Cancelled.")
            return EXIT_OK

        category_dirs(output_dir, categories)
        stats = run_harvest(
            client,
            tasks,
            progress=progress,
            batch_size=args.batch_size,
            workers=args.workers,
            stats=stats,
        )

    print(f"\n{_RULE}")
    print(f"  {stats.saved} layers saved, {stats.features:,} features")
    print(f"  {stats.empty} empty, {stats.skipped_done} already done, {stats.failed} failed")
    if stats.errors:
        print(f"\n  Problems ({len(stats.errors)}):")
        for message in stats.errors[:15]:
            print(f"    {message}")
        if len(stats.errors) > 15:
            print(f"    ... and {len(stats.errors) - 15} more")
    print(_RULE)

    if stats.interrupted:
        print("Interrupted. Re-run the same command to resume.")
        return EXIT_INTERRUPTED
    return EXIT_ERROR if stats.failed and not stats.saved else EXIT_OK


def _confirm() -> bool:
    try:
        return input("\n  Start harvest? [y/N]: ").strip().lower() in {"y", "yes"}
    except (KeyboardInterrupt, EOFError):
        print()
        return False


# -- merge -----------------------------------------------------------------


def cmd_merge(args: argparse.Namespace) -> int:
    from arcgis_harvester.merge import merge_category

    abbrev = args.state.upper()
    input_dir = Path(args.input) if args.input else Path("data") / abbrev / args.category
    output_base = (
        Path(args.output) if args.output else Path("outputs") / f"{abbrev.lower()}_{args.category}"
    )

    _merged, written = merge_category(
        input_dir,
        output_base,
        also_shapefile=args.shapefile,
        allow_mixed_geometry=args.allow_mixed_geometry,
    )
    for path in written:
        print(f"wrote {path}")
    return EXIT_OK


# -- parser ----------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="arcgis-harvest",
        description="Harvest ArcGIS FeatureLayers for US farmland parcel research.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-v", "--verbose", action="count", default=0, help="debug logging")
    common.add_argument("-q", "--quiet", action="store_true", help="warnings and errors only")
    common.add_argument("--config", metavar="FILE", help="alternative states.json")

    network = argparse.ArgumentParser(add_help=False)
    network.add_argument(
        "--rate-limit",
        type=float,
        default=DEFAULT_RATE_LIMIT,
        metavar="SECONDS",
        help=f"minimum gap between requests to one host (default: {DEFAULT_RATE_LIMIT})",
    )
    network.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        metavar="SECONDS",
        help=f"per-request timeout (default: {DEFAULT_TIMEOUT:g})",
    )
    network.add_argument(
        "--max-attempts",
        type=int,
        default=DEFAULT_MAX_ATTEMPTS,
        metavar="N",
        help=f"attempts per request before giving up (default: {DEFAULT_MAX_ATTEMPTS})",
    )
    network.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_WORKERS,
        metavar="N",
        help=f"concurrent batch requests per layer (default: {DEFAULT_WORKERS})",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    states = subparsers.add_parser(
        "states", parents=[common], help="list configured states and their servers"
    )
    states.add_argument("state", nargs="?", help="show detail for one state")
    states.set_defaults(func=cmd_states)

    probe = subparsers.add_parser(
        "probe",
        parents=[common, network],
        help="enumerate an ArcGIS server and summarise what it holds",
        description=(
            "Inspect a server before adding it to the config: how many services and "
            "layers it exposes, how they classify, and whether any look like parcels."
        ),
    )
    probe.add_argument("url", help="ArcGIS REST root or folder URL")
    probe.add_argument(
        "--base",
        metavar="URL",
        help="server root, when URL is a sub-folder (folder listings name services "
        "relative to the root, not to the folder)",
    )
    probe.add_argument(
        "--limit",
        type=int,
        default=40,
        metavar="N",
        help="services to inspect in detail (default: 40)",
    )
    probe.add_argument(
        "--check-parcels",
        action="store_true",
        help="also inspect layer metadata for ownership fields when no layer name matches",
    )
    probe.set_defaults(func=cmd_probe)

    harvest = subparsers.add_parser(
        "harvest",
        parents=[common, network],
        help="download a state's layers",
        description="Download every matching FeatureLayer for a state. Resumable: "
        "re-running the same command continues where it stopped.",
        epilog="examples:\n"
        "  arcgis-harvest harvest --state SD --dry-run\n"
        "  arcgis-harvest harvest --state SD --categories parcels plss\n"
        "  arcgis-harvest harvest --state 'North Dakota' --yes",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    harvest.add_argument("--state", "-s", required=True, help="abbreviation or full name")
    harvest.add_argument(
        "--output", "-o", metavar="DIR", help="output root (default: data/<STATE>)"
    )
    harvest.add_argument(
        "--categories",
        "-c",
        nargs="+",
        metavar="CAT",
        help=f"limit to some categories (default: all). Choices: {', '.join(sorted(ALL_CATEGORIES))}",
    )
    harvest.add_argument("--yes", "-y", action="store_true", help="skip the confirmation prompt")
    harvest.add_argument(
        "--dry-run", action="store_true", help="plan the run and print it, writing nothing"
    )
    harvest.add_argument("--limit", type=int, metavar="N", help="stop after N layers")
    harvest.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_SIZE,
        metavar="N",
        help=f"features per request, clamped to the server cap (default: {DEFAULT_BATCH_SIZE})",
    )
    harvest.add_argument(
        "--skip-pattern",
        action="append",
        metavar="TEXT",
        help="exclude services whose URL contains TEXT; repeatable",
    )
    harvest.set_defaults(func=cmd_harvest)

    merge = subparsers.add_parser(
        "merge", parents=[common], help="combine one category's GeoPackages into a single file"
    )
    merge.add_argument("--state", "-s", required=True, help="state abbreviation")
    merge.add_argument(
        "--category", "-c", default="parcels", help="category to merge (default: parcels)"
    )
    merge.add_argument("--input", "-i", metavar="DIR", help="override the input directory")
    merge.add_argument("--output", "-o", metavar="PATH", help="output path without extension")
    merge.add_argument(
        "--shapefile",
        action="store_true",
        help="also write a Shapefile (truncates field names to 10 characters)",
    )
    merge.add_argument(
        "--allow-mixed-geometry",
        action="store_true",
        help="permit merging different geometry types",
    )
    merge.set_defaults(func=cmd_merge)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    _configure_logging(args.verbose, args.quiet)
    # Subcommands that never open a socket still need these attributes for the
    # shared helpers above.
    for attribute, default in (("workers", DEFAULT_WORKERS), ("rate_limit", DEFAULT_RATE_LIMIT)):
        if not hasattr(args, attribute):
            setattr(args, attribute, default)

    try:
        return int(args.func(args))
    except HarvesterError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return EXIT_INTERRUPTED


if __name__ == "__main__":
    raise SystemExit(main())
