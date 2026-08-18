"""Tests for layer paging.

The batch-size clamp in :class:`TestBatchSizing` guards a silent data-loss bug.
Asking an ArcGIS server for more features than its ``maxRecordCount`` does not
error; it truncates the response. With object-ID batching that means the extra
IDs in the batch simply never come back, and the layer is written short with no
warning anywhere.
"""

from __future__ import annotations

import pytest

from arcgis_harvester.client import ArcGISError
from arcgis_harvester.download import (
    download_layer,
    effective_batch_size,
    fetch_batch,
    fetch_object_ids,
)
from tests.conftest import FakeClient, geojson_features

LAYER = "https://gis.example.gov/arcgis/rest/services/Parcels/FeatureServer/0"
QUERY = f"{LAYER}/query"


def _routes(ids, *, max_record_count=None, features_by_batch=None):
    """Wire up the three endpoints a layer download touches."""

    def query(params):
        if params.get("returnIdsOnly") == "true":
            return {"objectIds": list(ids)}
        requested = [int(value) for value in params["objectIds"].split(",")]
        if features_by_batch is not None:
            return {"features": features_by_batch(requested)}
        return {"features": geojson_features(len(requested), start=requested[0])}

    metadata: dict[str, object] = {"name": "Parcels"}
    if max_record_count is not None:
        metadata["maxRecordCount"] = max_record_count
    return {QUERY: query, LAYER: metadata}


class TestFetchObjectIds:
    def test_returns_the_id_list(self, fake_client: FakeClient):
        fake_client.routes[QUERY] = {"objectIds": [1, 2, 3]}
        assert fetch_object_ids(fake_client, LAYER) == [1, 2, 3]

    def test_accepts_the_older_ids_key(self, fake_client: FakeClient):
        """Which key holds the identifiers depends on the ArcGIS version."""
        fake_client.routes[QUERY] = {"ids": [7, 8]}
        assert fetch_object_ids(fake_client, LAYER) == [7, 8]

    def test_requests_identifiers_only(self, fake_client: FakeClient):
        """Geometry and attributes here would cost a full download twice over."""
        fake_client.routes[QUERY] = {"objectIds": []}
        fetch_object_ids(fake_client, LAYER)
        _url, params = fake_client.calls[0]
        assert params["returnIdsOnly"] == "true"
        assert params["where"] == "1=1"
        assert "outFields" not in params

    def test_applies_the_bounding_box_filter(self, fake_client: FakeClient):
        fake_client.routes[QUERY] = {"objectIds": [1]}
        fetch_object_ids(fake_client, LAYER, bbox="-104.06,42.48,-96.44,45.94")
        _url, params = fake_client.calls[0]
        assert params["geometry"] == "-104.06,42.48,-96.44,45.94"
        assert params["geometryType"] == "esriGeometryEnvelope"
        assert params["spatialRel"] == "esriSpatialRelIntersects"
        assert params["inSR"] == "4326"

    def test_omits_spatial_parameters_without_a_bbox(self, fake_client: FakeClient):
        fake_client.routes[QUERY] = {"objectIds": [1]}
        fetch_object_ids(fake_client, LAYER)
        assert "geometry" not in fake_client.calls[0][1]

    def test_empty_result_is_an_empty_list(self, fake_client: FakeClient):
        fake_client.routes[QUERY] = {"objectIds": []}
        assert fetch_object_ids(fake_client, LAYER) == []

    def test_warns_when_the_server_truncated_the_id_list(self, fake_client, caplog):
        """Silent truncation would look exactly like a small layer."""
        fake_client.routes[QUERY] = {"objectIds": [1, 2], "exceededTransferLimit": True}
        fetch_object_ids(fake_client, LAYER)
        assert "truncated" in caplog.text

    def test_a_layer_that_cannot_be_queried_raises(self, fake_client: FakeClient):
        """Distinguishable from an empty layer, so the caller can report it."""
        fake_client.routes[QUERY] = ArcGISError("Requested operation is not supported")
        with pytest.raises(ArcGISError):
            fetch_object_ids(fake_client, LAYER)


class TestBatchSizing:
    def test_clamps_to_the_server_cap(self):
        assert effective_batch_size({"maxRecordCount": 100}, 500) == 100

    def test_keeps_the_request_when_it_is_already_under_the_cap(self):
        assert effective_batch_size({"maxRecordCount": 2000}, 500) == 500

    def test_falls_back_when_the_server_does_not_advertise_a_cap(self):
        assert effective_batch_size({}, 500) == 500

    def test_ignores_a_nonsensical_cap(self):
        assert effective_batch_size({"maxRecordCount": 0}, 500) == 500
        assert effective_batch_size({"maxRecordCount": "many"}, 500) == 500

    def test_never_returns_zero(self):
        assert effective_batch_size({}, 0) == 1


class TestFetchBatch:
    def test_requests_geometry_and_all_fields_in_wgs84(self, fake_client: FakeClient):
        fake_client.routes[QUERY] = {"features": []}
        fetch_batch(fake_client, LAYER, [1, 2, 3])
        _url, params = fake_client.calls[0]
        assert params["objectIds"] == "1,2,3"
        assert params["outFields"] == "*"
        assert params["returnGeometry"] == "true"
        assert params["outSR"] == "4326"
        assert params["f"] == "geojson"

    def test_drops_malformed_entries(self, fake_client: FakeClient):
        fake_client.routes[QUERY] = {"features": [{"type": "Feature"}, None, "junk"]}
        assert fetch_batch(fake_client, LAYER, [1]) == [{"type": "Feature"}]


class TestDownloadLayer:
    def test_downloads_a_single_batch_layer(self, fake_client: FakeClient):
        fake_client.routes.update(_routes(range(1, 11)))
        frame = download_layer(fake_client, LAYER)
        assert frame is not None
        assert len(frame) == 10
        assert frame.crs.to_string() == "EPSG:4326"

    def test_pages_a_layer_larger_than_one_batch(self, fake_client: FakeClient):
        fake_client.routes.update(_routes(range(1, 1001)))
        frame = download_layer(fake_client, LAYER, batch_size=250, workers=1)
        assert frame is not None and len(frame) == 1000

    def test_respects_the_server_cap_over_the_requested_batch_size(self, fake_client: FakeClient):
        fake_client.routes.update(_routes(range(1, 101), max_record_count=25))
        download_layer(fake_client, LAYER, batch_size=500, workers=1)
        batch_calls = [
            params for url, params in fake_client.calls if url == QUERY and "objectIds" in params
        ]
        assert len(batch_calls) == 4, "server cap of 25 should force four batches"
        assert all(len(params["objectIds"].split(",")) <= 25 for params in batch_calls)

    def test_preserves_feature_order_across_concurrent_batches(self, fake_client: FakeClient):
        """Concurrency must not reshuffle the layer.

        Batches complete out of order under a thread pool; the output frame still
        has to match the server's ordering or downstream joins by row index break.
        """
        fake_client.routes.update(_routes(range(0, 200)))
        frame = download_layer(fake_client, LAYER, batch_size=20, workers=4)
        assert frame is not None
        assert list(frame["OBJECTID"]) == list(range(0, 200))

    def test_returns_none_for_an_empty_layer(self, fake_client: FakeClient):
        fake_client.routes.update(_routes([]))
        assert download_layer(fake_client, LAYER) is None

    def test_returns_none_when_ids_exist_but_no_features_come_back(self, fake_client):
        fake_client.routes.update(_routes(range(1, 5), features_by_batch=lambda ids: []))
        assert download_layer(fake_client, LAYER) is None

    def test_passes_the_bbox_to_the_id_query_only(self, fake_client: FakeClient):
        """Filtering once on the IDs is enough; repeating it per batch is waste."""
        fake_client.routes.update(_routes(range(1, 6)))
        download_layer(fake_client, LAYER, bbox="-104,42,-96,46")
        id_calls = [p for u, p in fake_client.calls if u == QUERY and "returnIdsOnly" in p]
        batch_calls = [p for u, p in fake_client.calls if u == QUERY and "objectIds" in p]
        assert all("geometry" in params for params in id_calls)
        assert all("geometry" not in params for params in batch_calls)

    def test_a_partial_failure_keeps_the_batches_that_worked(self, fake_client, caplog):
        """Most of a large layer beats none of it, and it is flagged, not hidden."""

        def features_by_batch(ids):
            if ids[0] == 21:
                raise ArcGISError("HTTP 500")
            return geojson_features(len(ids), start=ids[0])

        fake_client.routes.update(_routes(range(1, 41), features_by_batch=features_by_batch))
        frame = download_layer(fake_client, LAYER, batch_size=20, workers=1)
        assert frame is not None and len(frame) == 20
        assert "output is partial" in caplog.text

    def test_raises_when_every_batch_fails(self, fake_client: FakeClient):
        def always_fail(ids):
            raise ArcGISError("HTTP 500")

        fake_client.routes.update(_routes(range(1, 41), features_by_batch=always_fail))
        with pytest.raises(ArcGISError, match="all 2 batches failed"):
            download_layer(fake_client, LAYER, batch_size=20, workers=1)

    def test_rejects_a_worker_count_below_one(self, fake_client: FakeClient):
        with pytest.raises(ValueError, match="at least 1"):
            download_layer(fake_client, LAYER, workers=0)

    @pytest.mark.parametrize("workers", [1, 2, 8])
    def test_result_is_identical_regardless_of_concurrency(self, fake_client, workers):
        fake_client.routes.update(_routes(range(1, 101)))
        frame = download_layer(fake_client, LAYER, batch_size=10, workers=workers)
        assert frame is not None
        assert list(frame["OBJECTID"]) == list(range(1, 101))
