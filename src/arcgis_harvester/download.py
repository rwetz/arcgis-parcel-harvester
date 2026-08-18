"""Page a single ArcGIS FeatureLayer into a GeoDataFrame.

The ArcGIS query API caps how many features one request may return, so any layer
larger than that cap has to be fetched in pieces. There are two ways to do it and
the choice matters:

*Offset paging* (``resultOffset`` / ``resultRecordCount``) is simpler but is only
correct when the server supports it and applies a stable sort. Many older
ArcGIS deployments silently ignore ``resultOffset``, which yields the first page
repeated for every request: no error, wrong data.

*Object-ID batching* asks for the layer's identifier list once, then requests
explicit ID ranges. It works on every ArcGIS version back to 10.0, is
order-independent, and makes each request individually retryable because a batch
is defined by its IDs rather than by its position in a sequence. That is what
this module does.

Batches are fetched concurrently. Layer downloads are network-bound, so a handful
of workers turns a long serial wait into a short parallel one, while the client's
per-host rate limit keeps the total request rate polite regardless of worker
count.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor

import geopandas as gpd
import pandas as pd

from arcgis_harvester.client import (
    DEFAULT_BATCH_SIZE,
    DEFAULT_WORKERS,
    ArcGISClient,
    ArcGISError,
)

log = logging.getLogger(__name__)

#: Output coordinate reference system. WGS84 keeps every layer join-compatible
#: regardless of the projection the source server happens to publish.
OUTPUT_CRS = "EPSG:4326"

__all__ = [
    "DEFAULT_BATCH_SIZE",
    "DEFAULT_WORKERS",
    "OUTPUT_CRS",
    "download_layer",
    "effective_batch_size",
    "fetch_batch",
    "fetch_object_ids",
    "layer_metadata",
]


def _chunks(items: Sequence[int], size: int) -> Iterator[Sequence[int]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def layer_metadata(client: ArcGISClient, layer_url: str) -> dict[str, object]:
    """Fetch a layer's descriptor, or return an empty dict if unavailable.

    Callers treat missing metadata as "use the defaults" rather than as a
    failure, since the descriptor is an optimisation (batch sizing) and not a
    requirement.
    """
    try:
        return client.get_json(layer_url)
    except ArcGISError as exc:
        log.debug("no metadata for %s: %s", layer_url, exc)
        return {}


def effective_batch_size(metadata: dict[str, object], requested: int) -> int:
    """Reconcile the requested batch size with the server's advertised cap.

    Exceeding ``maxRecordCount`` does not error; the server just truncates the
    response, which with ID batching means silently dropped features. Clamping is
    what prevents that.
    """
    server_cap = metadata.get("maxRecordCount")
    if isinstance(server_cap, int) and server_cap > 0:
        return max(1, min(requested, server_cap))
    return max(1, requested)


def fetch_object_ids(client: ArcGISClient, layer_url: str, *, bbox: str | None = None) -> list[int]:
    """Return every object ID in the layer, optionally clipped to ``bbox``.

    Requests identifiers only, with no geometry or attributes, so the cost is one
    small response even for a layer with millions of features. The bounding box
    filter is applied here rather than per batch, which is what limits a national
    layer such as BLM cadastral to a single state's extent.

    Args:
        bbox: ``"min_lon,min_lat,max_lon,max_lat"`` in WGS84, or None for the
            whole layer.

    Returns:
        Object IDs, or an empty list if the layer holds nothing in range.

    Raises:
        ArcGISError: if the layer does not support querying at all, so the caller
            can report it rather than mistake it for an empty layer.
    """
    params: dict[str, object] = {"where": "1=1", "returnIdsOnly": "true"}
    if bbox:
        params.update(
            geometry=bbox,
            geometryType="esriGeometryEnvelope",
            spatialRel="esriSpatialRelIntersects",
            inSR="4326",
        )

    payload = client.get_json(f"{layer_url}/query", params)
    # Which key holds the IDs depends on the server version.
    ids = payload.get("objectIds") or payload.get("ids") or []

    if payload.get("exceededTransferLimit"):
        log.warning(
            "%s truncated its object ID list at %d; the layer holds more and this "
            "download will be partial",
            layer_url,
            len(ids),
        )
    return [int(value) for value in ids]


def fetch_batch(client: ArcGISClient, layer_url: str, ids: Sequence[int]) -> list[dict]:
    """Fetch one batch of features by object ID as GeoJSON.

    Requesting ``f=geojson`` lets geopandas build a frame directly instead of
    translating Esri JSON geometry by hand. Retries and pacing are the client's
    job, so a failure reaching here is final for this batch.
    """
    payload = client.get_json(
        f"{layer_url}/query",
        {
            "objectIds": ",".join(str(value) for value in ids),
            "outFields": "*",
            "returnGeometry": "true",
            "outSR": "4326",
            "f": "geojson",
        },
    )
    features = payload.get("features") or []
    return [feature for feature in features if isinstance(feature, dict)]


def download_layer(
    client: ArcGISClient,
    layer_url: str,
    *,
    bbox: str | None = None,
    batch_size: int = DEFAULT_BATCH_SIZE,
    workers: int = DEFAULT_WORKERS,
) -> gpd.GeoDataFrame | None:
    """Download a whole FeatureLayer and return it in EPSG:4326.

    Args:
        client: Shared HTTP client; its rate limit governs the real request rate.
        layer_url: Fully qualified layer URL, ending in the layer index.
        bbox: Optional WGS84 envelope filter.
        batch_size: Requested features per call, clamped to the server's cap.
        workers: Concurrent batch requests. One means fully serial.

    Returns:
        A GeoDataFrame, or None when the layer has no features in range.

    Raises:
        ArcGISError: if the ID query fails or every batch fails. A partial
            failure is logged and the successful batches are still returned,
            because most of a large layer is more useful than none of it, and the
            resume file will not record it as complete either way.
    """
    if workers < 1:
        raise ValueError("workers must be at least 1")

    ids = fetch_object_ids(client, layer_url, bbox=bbox)
    if not ids:
        return None

    size = effective_batch_size(layer_metadata(client, layer_url), batch_size)
    batches = list(_chunks(ids, size))
    log.debug("%s: %d features in %d batches of %d", layer_url, len(ids), len(batches), size)

    frames: list[gpd.GeoDataFrame] = []
    failures = 0

    def _run(batch: Sequence[int]) -> list[dict] | None:
        try:
            return fetch_batch(client, layer_url, batch)
        except ArcGISError as exc:
            log.warning("batch of %d failed for %s: %s", len(batch), layer_url, exc)
            return None

    # ThreadPoolExecutor.map preserves input order, so the output frame keeps the
    # server's feature order even though the requests complete out of order.
    with ThreadPoolExecutor(max_workers=min(workers, len(batches))) as pool:
        for index, features in enumerate(pool.map(_run, batches)):
            if features is None:
                failures += 1
                continue
            if features:
                frames.append(gpd.GeoDataFrame.from_features(features, crs=OUTPUT_CRS))
            if len(batches) > 20 and index and index % 20 == 0:
                log.info("  %s: %d/%d batches", layer_url.rsplit("/", 2)[-1], index, len(batches))

    if failures == len(batches):
        raise ArcGISError(f"all {failures} batches failed", url=layer_url)
    if failures:
        log.warning(
            "%s: %d of %d batches failed; output is partial", layer_url, failures, len(batches)
        )
    if not frames:
        return None

    merged = gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs=OUTPUT_CRS)
    return merged if len(merged) else None
