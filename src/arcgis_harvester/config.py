"""Load and validate the state and server configuration.

``data/states.json`` holds every state's WGS84 bounding box plus the ArcGIS
servers to query. National servers (NRCS, BLM) publish country-wide layers and
are clipped to the state's bounding box; state-run servers already contain only
that state's data, so clipping them is wasted work and is off by default.

Everything is validated at load time. A typo in a bounding box that shipped as a
harvest of the wrong half of a continent is a far more expensive failure than a
startup error, so the loader is strict about ordering, ranges, and required keys.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any

from arcgis_harvester.client import HarvesterError

#: Bounding box of the 50 states plus territories, used as a sanity envelope.
#: Alaska crosses the antimeridian, so its configured box legitimately reaches
#: the -180 edge.
_LON_RANGE = (-180.0, -60.0)
_LAT_RANGE = (15.0, 75.0)


class ConfigError(HarvesterError):
    """The configuration file is missing, malformed, or internally inconsistent."""


@dataclass(frozen=True, slots=True)
class ServerSpec:
    """One ArcGIS REST endpoint to crawl."""

    crawl_root: str
    """Where enumeration starts. May be a sub-folder of the server."""

    server_base: str | None
    """Server root used to build service URLs. ``None`` means same as
    ``crawl_root``; it must be set whenever ``crawl_root`` is a sub-folder."""

    label: str
    """Short name shown in logs and the run summary."""

    description: str = ""

    bbox_filter: bool = True
    """Whether to clip queries to the state bounding box. True for national
    servers, false for servers that only ever hold one state's data."""

    scope: str = "national"
    """Either ``"state"`` or ``"national"``. Affects presentation only."""

    @property
    def base(self) -> str:
        return (self.server_base or self.crawl_root).rstrip("/")


@dataclass(frozen=True, slots=True)
class StateSpec:
    """A state, its bounding box, and the servers configured for it."""

    abbrev: str
    name: str
    bbox: tuple[float, float, float, float]
    """(min_lon, min_lat, max_lon, max_lat) in WGS84."""

    servers: tuple[ServerSpec, ...]

    @property
    def bbox_str(self) -> str:
        """Bounding box as the comma-separated string the ArcGIS API expects."""
        return ",".join(str(value) for value in self.bbox)

    @property
    def state_servers(self) -> tuple[ServerSpec, ...]:
        return tuple(server for server in self.servers if server.scope == "state")

    @property
    def national_servers(self) -> tuple[ServerSpec, ...]:
        return tuple(server for server in self.servers if server.scope == "national")


def default_config_path() -> Path:
    """Path to the bundled ``states.json``.

    Read through ``importlib.resources`` so it resolves whether the package is
    installed as a wheel, in editable mode, or run from a source checkout.
    """
    return Path(str(resources.files("arcgis_harvester") / "data" / "states.json"))


def _validate_bbox(raw: Any, where: str) -> tuple[float, float, float, float]:
    """Coerce and sanity-check a bounding box, or raise :class:`ConfigError`."""
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        raise ConfigError(f"{where}: bbox must be a list of 4 numbers, got {raw!r}")
    try:
        min_lon, min_lat, max_lon, max_lat = (float(value) for value in raw)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{where}: bbox values must be numbers, got {raw!r}") from exc

    if min_lon >= max_lon or min_lat >= max_lat:
        raise ConfigError(
            f"{where}: bbox must be ordered [min_lon, min_lat, max_lon, max_lat], got {raw!r}"
        )
    for value, (low, high), axis in (
        (min_lon, _LON_RANGE, "min_lon"),
        (max_lon, _LON_RANGE, "max_lon"),
        (min_lat, _LAT_RANGE, "min_lat"),
        (max_lat, _LAT_RANGE, "max_lat"),
    ):
        if not low <= value <= high:
            raise ConfigError(f"{where}: {axis} {value} is outside the US range {low}..{high}")
    return (min_lon, min_lat, max_lon, max_lat)


def _parse_server(raw: Any, where: str, scope: str, default_bbox_filter: bool) -> ServerSpec:
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: server entry must be an object, got {type(raw).__name__}")

    crawl_root = raw.get("crawl_root")
    if not isinstance(crawl_root, str) or not crawl_root.startswith(("http://", "https://")):
        raise ConfigError(
            f"{where}: crawl_root must be an absolute http(s) URL, got {crawl_root!r}"
        )

    label = raw.get("label")
    if not isinstance(label, str) or not label.strip():
        raise ConfigError(f"{where}: label is required")

    server_base = raw.get("server_base")
    if server_base is not None and not isinstance(server_base, str):
        raise ConfigError(f"{where}: server_base must be a string or null")
    if server_base and not crawl_root.startswith(server_base.rstrip("/")):
        raise ConfigError(
            f"{where}: crawl_root {crawl_root!r} is not under server_base {server_base!r}"
        )

    return ServerSpec(
        crawl_root=crawl_root.rstrip("/"),
        server_base=server_base,
        label=label.strip(),
        description=str(raw.get("description") or ""),
        bbox_filter=bool(raw.get("bbox_filter", default_bbox_filter)),
        scope=scope,
    )


def load_config(path: Path | str | None = None) -> dict[str, StateSpec]:
    """Parse ``states.json`` into validated :class:`StateSpec` objects.

    Args:
        path: Config file to read. Defaults to the bundled one.

    Returns:
        Mapping of uppercase state abbreviation to its spec.

    Raises:
        ConfigError: if the file is missing, is not valid JSON, or fails any
            structural or geographic check.
    """
    config_path = Path(path) if path else default_config_path()
    if not config_path.exists():
        raise ConfigError(f"config file not found: {config_path}")

    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{config_path}: invalid JSON at line {exc.lineno}: {exc.msg}") from exc

    if not isinstance(raw, dict) or not isinstance(raw.get("states"), dict):
        raise ConfigError(f"{config_path}: expected a top-level object with a 'states' key")

    national = tuple(
        _parse_server(entry, f"national_servers[{i}]", "national", default_bbox_filter=True)
        for i, entry in enumerate(raw.get("national_servers") or [])
    )

    states: dict[str, StateSpec] = {}
    for key, entry in raw["states"].items():
        where = f"states.{key}"
        if not isinstance(entry, dict):
            raise ConfigError(f"{where}: expected an object")

        abbrev = str(entry.get("abbrev") or key).upper()
        if abbrev != key.upper():
            raise ConfigError(f"{where}: abbrev {abbrev!r} does not match its key {key!r}")

        name = entry.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ConfigError(f"{where}: name is required")

        state_servers = tuple(
            _parse_server(server, f"{where}.state_servers[{i}]", "state", default_bbox_filter=False)
            for i, server in enumerate(entry.get("state_servers") or [])
        )

        states[abbrev] = StateSpec(
            abbrev=abbrev,
            name=name.strip(),
            bbox=_validate_bbox(entry.get("bbox"), where),
            servers=state_servers + national,
        )

    if not states:
        raise ConfigError(f"{config_path}: no states defined")
    return states


def resolve_state(states: dict[str, StateSpec], query: str) -> StateSpec:
    """Look up a state by abbreviation, full name, or unambiguous prefix.

    Matching runs from most to least precise so that an exact answer is never
    shadowed by a loose one. "Virginia" resolves to Virginia even though it is
    also a substring of "West Virginia".

    Raises:
        ConfigError: if nothing matches, or if a partial match is ambiguous. The
            message lists the candidates so the user can disambiguate.
    """
    needle = query.strip()
    if not needle:
        raise ConfigError("no state given")

    if (exact := states.get(needle.upper())) is not None:
        return exact

    lowered = needle.lower()
    for spec in states.values():
        if spec.name.lower() == lowered:
            return spec

    partial = [spec for spec in states.values() if lowered in spec.name.lower()]
    if len(partial) == 1:
        return partial[0]
    if partial:
        names = ", ".join(sorted(f"{spec.name} ({spec.abbrev})" for spec in partial))
        raise ConfigError(f"ambiguous state {query!r}; matches {names}. Use the abbreviation.")

    raise ConfigError(f"unknown state {query!r}. Valid abbreviations: {', '.join(sorted(states))}")
