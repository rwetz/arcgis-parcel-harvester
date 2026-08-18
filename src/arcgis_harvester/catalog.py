"""Walk an ArcGIS REST server and enumerate its services and layers.

An ArcGIS REST catalog is a tree of folders and services::

    /rest/services
        /DOR
            /DOR_Parcels/FeatureServer
            /DOR_TaxRates/MapServer
        /Boundaries/FeatureServer      <- services also live at the root

Two details of the format are easy to get wrong and both are handled here.

*Folder listings return names that already include the folder prefix.* Querying
``/rest/services/DOR`` yields ``{"name": "DOR/DOR_Parcels"}``, not
``{"name": "DOR_Parcels"}``. A service URL must therefore be built from the
server root, never from the folder URL being crawled, or it comes out as
``/services/DOR/DOR/DOR_Parcels``.

*The tree is not guaranteed to be a tree.* Misconfigured servers can list a
folder that resolves back to an ancestor. The crawl tracks visited URLs and
enforces a depth ceiling so a malformed catalog cannot spin forever.
"""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass

from arcgis_harvester.client import ArcGISClient, ArcGISError

log = logging.getLogger(__name__)

#: Deepest folder nesting to follow. Real catalogs are two or three levels; a
#: ceiling turns a pathological server into a warning instead of a hang.
MAX_DEPTH = 6

#: Esri management endpoints that hold no GIS data.
SKIP_FOLDERS = frozenset({"utilities", "system", "hosted_admin"})

#: Service types that expose queryable feature layers. ImageServer and
#: GPServer cannot be paged into a GeoDataFrame, so they are never listed.
QUERYABLE_SERVICE_TYPES = frozenset({"FeatureServer", "MapServer"})


@dataclass(frozen=True, slots=True)
class Layer:
    """One queryable FeatureLayer inside a service."""

    service_url: str
    layer_id: int
    name: str

    @property
    def url(self) -> str:
        """Fully qualified layer URL, the thing that gets queried."""
        return f"{self.service_url}/{self.layer_id}"

    @property
    def service_slug(self) -> str:
        """Path of the service below ``/services/``, flattened for filenames.

        Falls back to the host when the URL has no ``/services/`` segment, which
        keeps a malformed entry from producing a filename containing the whole
        URL.
        """
        if "/services/" in self.service_url:
            return self.service_url.split("/services/", 1)[1].replace("/", "_")
        return self.service_url.rsplit("/", 1)[-1] or "service"


def crawl_services(
    client: ArcGISClient,
    root: str,
    *,
    base: str | None = None,
    max_depth: int = MAX_DEPTH,
) -> list[str]:
    """Enumerate every queryable service URL at or below ``root``.

    Args:
        client: Shared HTTP client.
        root: Where to start. May be the server root or any sub-folder.
        base: Server root used to build fully qualified service URLs. Required
            when ``root`` is a sub-folder, because folder listings return names
            relative to the server root rather than to the folder. Defaults to
            ``root``.
        max_depth: Folder levels to descend below ``root``.

    Returns:
        Deduplicated service URLs in discovery order. Unreachable sub-folders are
        logged and skipped rather than aborting the crawl, so one broken folder
        does not cost the whole server.

    Raises:
        ArcGISError: if ``root`` itself is unreachable. A caller cannot
            meaningfully continue past that, so it propagates.
    """
    base = (base or root).rstrip("/")
    services: list[str] = []
    seen_services: set[str] = set()
    visited: set[str] = set()
    queue: deque[tuple[str, int]] = deque([(root.rstrip("/"), 0)])

    while queue:
        url, depth = queue.popleft()
        if url in visited:
            continue
        visited.add(url)

        try:
            payload = client.get_json(url)
        except ArcGISError as exc:
            if depth == 0:
                raise
            log.warning("skipping unreachable folder %s: %s", url, exc)
            continue

        for service in payload.get("services") or []:
            name, service_type = service.get("name"), service.get("type")
            if not name or service_type not in QUERYABLE_SERVICE_TYPES:
                continue
            service_url = f"{base}/{name}/{service_type}"
            if service_url not in seen_services:
                seen_services.add(service_url)
                services.append(service_url)

        if depth >= max_depth:
            log.warning("depth limit %d reached at %s; not descending", max_depth, url)
            continue

        for folder in payload.get("folders") or []:
            if folder.lower() in SKIP_FOLDERS:
                continue
            queue.append((f"{url}/{folder}", depth + 1))

    return services


def list_layers(client: ArcGISClient, service_url: str) -> list[Layer]:
    """List the queryable feature layers in one service.

    Tables are excluded: they have no geometry, so there is nothing to write to a
    GeoPackage. Group layers are excluded too, since their features live in the
    child layers that are listed separately.

    A service that cannot be inspected yields an empty list and a warning. One
    dead service among thousands should not end a harvest.
    """
    try:
        payload = client.get_json(service_url)
    except ArcGISError as exc:
        log.warning("skipping service %s: %s", service_url, exc)
        return []

    layers: list[Layer] = []
    for entry in payload.get("layers") or []:
        if entry.get("type") != "Feature Layer":
            continue
        layer_id, name = entry.get("id"), entry.get("name")
        if layer_id is None:
            continue
        layers.append(Layer(service_url, int(layer_id), str(name or f"layer_{layer_id}")))
    return layers


def looks_like_parcel_layer(client: ArcGISClient, layer_url: str) -> bool:
    """Report whether a layer's metadata mentions parcel or ownership data.

    Scans the whole metadata document, not just the layer title, so a layer named
    "Layer 0" still matches on field names like ``OWNER_NAME`` or ``APN``. Useful
    for triaging an unfamiliar server before committing to a full harvest; a
    match is a strong hint, not a guarantee.
    """
    keywords = ("parcel", "ownership", "owner_", "cadastr", "apn", "assess", "taxroll")
    try:
        payload = client.get_json(layer_url)
    except ArcGISError:
        return False
    haystack = str(payload).lower()
    return any(keyword in haystack for keyword in keywords)
