"""Drive the harvest: enumerate, filter, download, write, and track resume state.

A full-state harvest is thousands of HTTP requests over several hours against
servers that are sometimes slow and occasionally down. The design assumptions
follow from that:

*Every run is resumable.* Progress is committed after each layer, so an
interruption at hour three costs one layer, not three hours.

*Every write is atomic.* Files land at a temporary path and are renamed into
place only once complete. Rename is atomic within a filesystem, so an interrupted
download can never leave a truncated GeoPackage that the next run would mistake
for finished work. This is the difference between resumable and merely restartable.

*Failure is per-layer.* One unreachable service, one layer without query support,
one malformed geometry: each is logged and skipped. Only a failure that makes the
whole run meaningless, such as an unreachable server root, stops anything.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import tempfile
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from arcgis_harvester.catalog import Layer, crawl_services, list_layers
from arcgis_harvester.categorize import ALL_CATEGORIES, categorize
from arcgis_harvester.client import ArcGISClient, ArcGISError
from arcgis_harvester.config import ServerSpec, StateSpec

log = logging.getLogger(__name__)

#: Services excluded before any layer is inspected, matched case-insensitively
#: against the service URL. These are real endpoints on the configured servers
#: that carry no farmland signal; skipping them at the URL level avoids thousands
#: of pointless metadata requests. Extend with ``--skip-pattern``.
DEFAULT_SKIP_PATTERNS: tuple[str, ...] = (
    "SpeciesDistribution",  # several hundred wildlife habitat maps
    "ARCH_DOE",  # archaeological survey of bridges and structures
    "ARCH_Historic",  # historic districts
    "DP54_Broadband",  # broadband coverage
    "DOH_DOH",  # department of health datasets
    "PUC_PUC",  # utilities commission reference lines
    "RecreationalTrails",
    "BoatRamps",
    "GPCH_",  # greater prairie chicken habitat
    "STGR_",  # sharp-tailed grouse habitat
    "SageGrouse",
    "WhoopingCrane",
    "AISInfested",  # aquatic invasive species
    "BeneficialUse",  # water quality use designations
    "ImpairedWater",  # EPA 303(d) listings
    "TownshipLevelEOs",  # wildlife element occurrences
    "UndisturbedLands",
    "COAs_",  # crucial habitat opportunity areas
    "uploadLayer",  # scratch upload endpoints
    "SampleWorldCities",  # Esri sample data
)

#: ext4 and APFS cap a filename at 255 bytes. Layer and service names are
#: concatenated, so long ones must be truncated before they raise OSError.
MAX_FILENAME_LENGTH = 120

_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def safe_filename(text: str, *, max_length: int = MAX_FILENAME_LENGTH) -> str:
    """Turn an arbitrary layer name into a portable filename component.

    Strips the characters Windows rejects, collapses whitespace, and truncates
    with a short hash suffix so that two long names sharing a prefix cannot
    collapse onto the same file.
    """
    cleaned = _UNSAFE.sub("_", text).strip(" .")
    cleaned = re.sub(r"\s+", "_", cleaned)
    cleaned = re.sub(r"_{2,}", "_", cleaned).strip("_")
    if not cleaned:
        cleaned = "unnamed"
    if len(cleaned) > max_length:
        # blake2s rather than the builtin hash(): string hashing is randomised
        # per process, so hash() would give the same layer a different filename
        # on every run and break resume.
        digest = hashlib.blake2s(cleaned.encode("utf-8"), digest_size=3).hexdigest()
        cleaned = f"{cleaned[: max_length - 7]}_{digest}"
    return cleaned


class Progress:
    """Resume state for one output directory.

    Stored as JSON keyed by layer URL. Recording the feature count and timestamp
    alongside each URL costs nothing and turns the file into an audit trail of
    what a run actually produced.

    A file written by an older version as a bare list of URLs is still readable,
    so upgrading does not force a re-harvest.
    """

    VERSION = 1

    def __init__(self, path: Path):
        self.path = Path(path)
        self.entries: dict[str, dict[str, object]] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            log.warning("ignoring unreadable progress file %s: %s", self.path, exc)
            return

        if isinstance(raw, list):  # legacy format: a bare list of completed URLs
            self.entries = {str(url): {} for url in raw}
        elif isinstance(raw, dict):
            layers = raw.get("layers")
            if isinstance(layers, dict):
                self.entries = {
                    str(k): dict(v) if isinstance(v, dict) else {} for k, v in layers.items()
                }

    def __contains__(self, layer_url: object) -> bool:
        return layer_url in self.entries

    def __len__(self) -> int:
        return len(self.entries)

    def record(self, layer_url: str, **details: object) -> None:
        """Mark a layer done and flush to disk immediately.

        Flushing per layer rather than at the end is what makes an interrupted
        run cost exactly one layer of repeated work.
        """
        self.entries[layer_url] = {
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            **details,
        }
        self.save()

    def save(self) -> None:
        """Write the file atomically.

        A plain ``open(path, "w")`` truncates before it writes, so an interrupt
        mid-write leaves an empty or half-written file and the next run re-does
        everything. Writing to a sibling temp file and renaming avoids that; the
        rename is atomic because both paths are on the same filesystem.
        """
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": self.VERSION,
            "updated": datetime.now(UTC).isoformat(timespec="seconds"),
            "layers": self.entries,
        }
        descriptor, temp_name = tempfile.mkstemp(
            dir=self.path.parent, prefix=".progress-", suffix=".tmp"
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, indent=2, sort_keys=True)
            os.replace(temp_name, self.path)
        except BaseException:
            Path(temp_name).unlink(missing_ok=True)
            raise


@dataclass(slots=True)
class HarvestTask:
    """One layer queued for download, with everything needed to write it."""

    layer: Layer
    category: str
    bbox: str | None
    server_label: str
    output_path: Path


@dataclass(slots=True)
class HarvestStats:
    """Outcome counters for a run."""

    saved: int = 0
    features: int = 0
    empty: int = 0
    skipped_done: int = 0
    failed: int = 0
    services: int = 0
    services_skipped: int = 0
    interrupted: bool = False
    errors: list[str] = field(default_factory=list)

    @property
    def considered(self) -> int:
        return self.saved + self.empty + self.skipped_done + self.failed


def should_skip_service(service_url: str, patterns: Iterable[str]) -> bool:
    """Whether a service URL matches any exclusion pattern (case-insensitive)."""
    lowered = service_url.lower()
    return any(pattern.lower() in lowered for pattern in patterns)


def plan_harvest(
    client: ArcGISClient,
    state: StateSpec,
    *,
    categories: frozenset[str] | set[str] = ALL_CATEGORIES,
    output_dir: Path,
    progress: Progress,
    skip_patterns: Iterable[str] = DEFAULT_SKIP_PATTERNS,
    stats: HarvestStats | None = None,
) -> list[HarvestTask]:
    """Enumerate every server and return the layers that still need downloading.

    Planning is separated from execution so ``--dry-run`` exercises the identical
    discovery, filtering, and naming logic that a real run would, rather than an
    approximation of it. A dry run that does not match the real run is worse than
    no dry run at all.

    Layers already recorded in ``progress`` are excluded here. Layers that fall
    outside ``categories`` are excluded but deliberately *not* recorded as done,
    so extending the vocabulary in ``categorize`` and re-running picks them up.
    """
    stats = stats or HarvestStats()
    patterns = tuple(skip_patterns)
    tasks: list[HarvestTask] = []
    seen_outputs: set[Path] = set()

    for server in state.servers:
        bbox = state.bbox_str if server.bbox_filter else None
        log.info("enumerating [%s] %s", server.label, server.crawl_root)
        try:
            services = crawl_services(client, server.crawl_root, base=server.server_base)
        except ArcGISError as exc:
            message = f"[{server.label}] unreachable: {exc}"
            log.warning("%s", message)
            stats.errors.append(message)
            continue

        kept = [url for url in services if not should_skip_service(url, patterns)]
        stats.services += len(kept)
        stats.services_skipped += len(services) - len(kept)
        log.info("  %d services (%d excluded)", len(kept), len(services) - len(kept))

        for service_url in kept:
            for layer in list_layers(client, service_url):
                if layer.url in progress:
                    stats.skipped_done += 1
                    continue

                category = categorize(f"{layer.service_slug} {layer.name}")
                if category not in categories:
                    continue

                filename = (
                    f"{safe_filename(layer.service_slug)}_{layer.layer_id}"
                    f"_{safe_filename(layer.name)}.gpkg"
                )
                output_path = output_dir / category / filename
                if output_path in seen_outputs:
                    # Two services can expose identically named layers. Suffixing
                    # with the server label keeps both instead of overwriting one.
                    output_path = output_path.with_name(
                        f"{output_path.stem}_{safe_filename(server.label)}.gpkg"
                    )
                seen_outputs.add(output_path)

                tasks.append(
                    HarvestTask(
                        layer=layer,
                        category=category,
                        bbox=bbox,
                        server_label=server.label,
                        output_path=output_path,
                    )
                )
    return tasks


def write_geopackage(frame: object, path: Path) -> None:
    """Write a GeoDataFrame to ``path`` atomically.

    The frame is written beside the destination and renamed on success. Without
    this, an interrupt during a multi-hundred-megabyte write leaves a partial
    ``.gpkg`` that the next run sees as already present and skips, silently
    poisoning the dataset.

    Two details make the temp file work with GDAL. It keeps a ``.gpkg``
    extension, because the GPKG driver refuses to write to anything else. And the
    table name inside the container is passed explicitly, derived from the *final*
    filename: left to itself GDAL names the table after the file it is writing,
    which would bake the temporary name into the finished GeoPackage.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f".{path.stem}.part.gpkg")
    try:
        frame.to_file(  # type: ignore[attr-defined]
            temp_path, driver="GPKG", layer=safe_filename(path.stem, max_length=60)
        )
        os.replace(temp_path, path)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise


def run_harvest(
    client: ArcGISClient,
    tasks: list[HarvestTask],
    *,
    progress: Progress,
    batch_size: int,
    workers: int,
    stats: HarvestStats | None = None,
) -> HarvestStats:
    """Download every planned layer, writing GeoPackages and recording progress.

    Ctrl-C stops the run cleanly: the in-flight layer is abandoned without being
    recorded, everything already finished stays recorded, and the caller is told
    the run was interrupted so it can exit with a non-zero status.
    """
    from arcgis_harvester.download import download_layer  # deferred: pulls in geopandas

    stats = stats or HarvestStats()
    total = len(tasks)
    started = time.monotonic()

    for index, task in enumerate(tasks, start=1):
        label = f"{task.layer.service_slug} / {task.layer.name}"

        if task.output_path.exists():
            # A previous run wrote the file but was killed before recording it.
            # The write was atomic, so the file's presence means it is complete.
            progress.record(task.layer.url, path=str(task.output_path), note="already on disk")
            stats.skipped_done += 1
            continue

        log.info("[%d/%d] [%s] %s", index, total, task.category, label)
        try:
            frame = download_layer(
                client,
                task.layer.url,
                bbox=task.bbox,
                batch_size=batch_size,
                workers=workers,
            )
        except KeyboardInterrupt:
            log.warning("interrupted; %d layers saved, progress written", stats.saved)
            stats.interrupted = True
            return stats
        except ArcGISError as exc:
            log.warning("  failed: %s", exc)
            stats.failed += 1
            stats.errors.append(f"{label}: {exc}")
            continue

        if frame is None or len(frame) == 0:
            log.info("  empty in range, nothing to write")
            progress.record(task.layer.url, features=0)
            stats.empty += 1
            continue

        try:
            write_geopackage(frame, task.output_path)
        except KeyboardInterrupt:
            stats.interrupted = True
            return stats
        except Exception as exc:  # geopandas raises driver-specific errors
            log.warning("  could not write %s: %s", task.output_path, exc)
            stats.failed += 1
            stats.errors.append(f"{label}: write failed: {exc}")
            continue

        count = len(frame)
        log.info("  %s features -> %s", f"{count:,}", task.output_path)
        progress.record(task.layer.url, features=count, path=str(task.output_path))
        stats.saved += 1
        stats.features += count

    log.info("finished in %.1f minutes", (time.monotonic() - started) / 60)
    return stats


def category_dirs(output_dir: Path, categories: Iterable[str]) -> None:
    """Create one output directory per category."""
    for category in categories:
        (output_dir / category).mkdir(parents=True, exist_ok=True)


def server_summary(state: StateSpec) -> list[tuple[ServerSpec, str]]:
    """Pair each configured server with the bbox it will be queried under."""
    return [
        (server, state.bbox_str if server.bbox_filter else "no filter") for server in state.servers
    ]
