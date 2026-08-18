"""Tests for server enumeration.

The folder-prefix case in :class:`TestFolderPrefixes` is the one that matters
most. ArcGIS folder listings return service names that already contain the folder
path, so building a URL from the folder being crawled instead of from the server
root produces a doubled path that 404s on every request. It is silent, it looks
correct in the logs, and it costs a whole server's worth of data.
"""

from __future__ import annotations

import pytest

from arcgis_harvester.catalog import (
    MAX_DEPTH,
    Layer,
    crawl_services,
    list_layers,
    looks_like_parcel_layer,
)
from arcgis_harvester.client import ArcGISError
from tests.conftest import FakeClient, layers_payload, service_payload

ROOT = "https://gis.example.gov/arcgis/rest/services"


class TestFlatServer:
    def test_lists_services_at_the_root(self, fake_client: FakeClient):
        fake_client.routes[ROOT] = service_payload(
            services=[("Parcels", "FeatureServer"), ("TaxRates", "MapServer")]
        )
        assert crawl_services(fake_client, ROOT) == [
            f"{ROOT}/Parcels/FeatureServer",
            f"{ROOT}/TaxRates/MapServer",
        ]

    def test_ignores_service_types_that_cannot_be_queried(self, fake_client: FakeClient):
        # ImageServer holds rasters and GPServer holds geoprocessing tasks;
        # neither can be paged into a GeoDataFrame.
        fake_client.routes[ROOT] = service_payload(
            services=[
                ("Parcels", "FeatureServer"),
                ("Imagery", "ImageServer"),
                ("Buffer", "GPServer"),
            ]
        )
        assert crawl_services(fake_client, ROOT) == [f"{ROOT}/Parcels/FeatureServer"]

    def test_handles_an_empty_catalog(self, fake_client: FakeClient):
        fake_client.routes[ROOT] = service_payload()
        assert crawl_services(fake_client, ROOT) == []

    def test_tolerates_missing_keys(self, fake_client: FakeClient):
        fake_client.routes[ROOT] = {"currentVersion": 10.81}
        assert crawl_services(fake_client, ROOT) == []


class TestFolderPrefixes:
    def test_service_urls_are_built_from_the_root_not_the_folder(self, fake_client: FakeClient):
        """A folder listing names its services relative to the server root.

        Crawling ``/services/DOR`` returns ``{"name": "DOR/Parcels"}``. Appending
        that to the folder URL yields ``/services/DOR/DOR/Parcels``, which does
        not exist.
        """
        fake_client.routes[ROOT] = service_payload(folders=["DOR"])
        fake_client.routes[f"{ROOT}/DOR"] = service_payload(
            services=[("DOR/Parcels", "FeatureServer")]
        )
        assert crawl_services(fake_client, ROOT) == [f"{ROOT}/DOR/Parcels/FeatureServer"]

    def test_crawling_a_subfolder_needs_an_explicit_base(self, fake_client: FakeClient):
        """Starting mid-tree is how the NRCS and BLM servers are configured.

        Only the soils folder is wanted, but names inside it are still relative
        to the server root, so ``base`` has to be given.
        """
        fake_client.routes[f"{ROOT}/soils"] = service_payload(
            services=[("soils/gssurgo", "MapServer")]
        )
        assert crawl_services(fake_client, f"{ROOT}/soils", base=ROOT) == [
            f"{ROOT}/soils/gssurgo/MapServer"
        ]

    def test_nested_folders_are_all_reachable(self, fake_client: FakeClient):
        fake_client.routes[ROOT] = service_payload(folders=["A"])
        fake_client.routes[f"{ROOT}/A"] = service_payload(
            services=[("A/One", "FeatureServer")], folders=["B"]
        )
        fake_client.routes[f"{ROOT}/A/B"] = service_payload(services=[("A/B/Two", "FeatureServer")])
        assert crawl_services(fake_client, ROOT) == [
            f"{ROOT}/A/One/FeatureServer",
            f"{ROOT}/A/B/Two/FeatureServer",
        ]

    def test_a_trailing_slash_does_not_double_up(self, fake_client: FakeClient):
        fake_client.routes[ROOT] = service_payload(services=[("Parcels", "FeatureServer")])
        assert crawl_services(fake_client, f"{ROOT}/") == [f"{ROOT}/Parcels/FeatureServer"]


class TestRobustness:
    def test_a_folder_cycle_terminates(self, fake_client: FakeClient):
        """A folder that resolves back to an ancestor must not loop forever."""
        fake_client.routes[ROOT] = service_payload(folders=["loop"])
        fake_client.routes[f"{ROOT}/loop"] = service_payload(
            services=[("loop/Parcels", "FeatureServer")], folders=["loop"]
        )
        # The visited set stops the second visit to the same URL.
        result = crawl_services(fake_client, ROOT)
        assert result == [f"{ROOT}/loop/Parcels/FeatureServer"]

    def test_depth_is_bounded(self, fake_client: FakeClient):
        """A server generating folders on demand cannot make the crawl hang."""
        url = ROOT
        for _ in range(MAX_DEPTH + 4):
            fake_client.routes[url] = service_payload(folders=["deeper"])
            url = f"{url}/deeper"
        crawl_services(fake_client, ROOT)
        # One request for the root plus one per level down to the ceiling.
        assert len(fake_client.calls) == MAX_DEPTH + 1

    def test_skips_the_esri_utilities_folder(self, fake_client: FakeClient):
        fake_client.routes[ROOT] = service_payload(folders=["Utilities", "DOR"])
        fake_client.routes[f"{ROOT}/DOR"] = service_payload()
        crawl_services(fake_client, ROOT)
        assert f"{ROOT}/Utilities" not in fake_client.urls_called()

    def test_an_unreachable_subfolder_does_not_abort_the_crawl(self, fake_client: FakeClient):
        fake_client.routes[ROOT] = service_payload(
            services=[("Root", "FeatureServer")], folders=["broken", "good"]
        )
        fake_client.routes[f"{ROOT}/broken"] = ArcGISError("HTTP 500")
        fake_client.routes[f"{ROOT}/good"] = service_payload(
            services=[("good/Parcels", "FeatureServer")]
        )
        assert crawl_services(fake_client, ROOT) == [
            f"{ROOT}/Root/FeatureServer",
            f"{ROOT}/good/Parcels/FeatureServer",
        ]

    def test_an_unreachable_root_propagates(self, fake_client: FakeClient):
        """Nothing useful follows from a dead server root, so the caller decides."""
        fake_client.routes[ROOT] = ArcGISError("connection reset")
        with pytest.raises(ArcGISError, match="connection reset"):
            crawl_services(fake_client, ROOT)

    def test_duplicate_services_are_returned_once(self, fake_client: FakeClient):
        fake_client.routes[ROOT] = service_payload(
            services=[("Parcels", "FeatureServer"), ("Parcels", "FeatureServer")]
        )
        assert crawl_services(fake_client, ROOT) == [f"{ROOT}/Parcels/FeatureServer"]


class TestListLayers:
    SERVICE = f"{ROOT}/DOR/Parcels/FeatureServer"

    def test_lists_feature_layers(self, fake_client: FakeClient):
        fake_client.routes[self.SERVICE] = layers_payload((0, "Tax Parcels"), (1, "Lots"))
        layers = list_layers(fake_client, self.SERVICE)
        assert [(layer.layer_id, layer.name) for layer in layers] == [
            (0, "Tax Parcels"),
            (1, "Lots"),
        ]

    def test_excludes_tables(self, fake_client: FakeClient):
        """Tables have no geometry, so there is nothing to write to a GeoPackage."""
        fake_client.routes[self.SERVICE] = layers_payload(
            (0, "Tax Parcels"), tables=[(1, "Owner Records")]
        )
        assert [layer.name for layer in list_layers(fake_client, self.SERVICE)] == ["Tax Parcels"]

    def test_excludes_group_layers(self, fake_client: FakeClient):
        fake_client.routes[self.SERVICE] = {
            "layers": [
                {"id": 0, "name": "Group", "type": "Group Layer"},
                {"id": 1, "name": "Parcels", "type": "Feature Layer"},
            ]
        }
        assert [layer.name for layer in list_layers(fake_client, self.SERVICE)] == ["Parcels"]

    def test_layer_id_zero_is_not_treated_as_missing(self, fake_client: FakeClient):
        """Layer 0 is the most common layer id; a falsiness check would drop it."""
        fake_client.routes[self.SERVICE] = layers_payload((0, "Parcels"))
        assert [layer.layer_id for layer in list_layers(fake_client, self.SERVICE)] == [0]

    def test_a_dead_service_yields_nothing_rather_than_raising(self, fake_client: FakeClient):
        """One broken service among thousands must not end a harvest."""
        fake_client.routes[self.SERVICE] = ArcGISError("HTTP 500")
        assert list_layers(fake_client, self.SERVICE) == []


class TestLayerNaming:
    def test_url_appends_the_layer_id(self):
        layer = Layer(f"{ROOT}/DOR/Parcels/FeatureServer", 3, "Tax Parcels")
        assert layer.url == f"{ROOT}/DOR/Parcels/FeatureServer/3"

    def test_slug_is_the_path_below_services(self):
        layer = Layer(f"{ROOT}/DOR/Parcels/FeatureServer", 0, "Tax Parcels")
        assert layer.service_slug == "DOR_Parcels_FeatureServer"

    def test_slug_falls_back_without_a_services_segment(self):
        """A malformed URL must not become a filename containing the whole URL."""
        layer = Layer("https://gis.example.gov/weird/Parcels", 0, "Parcels")
        assert layer.service_slug == "Parcels"


class TestParcelHeuristic:
    LAYER = f"{ROOT}/Mystery/FeatureServer/0"

    def test_matches_on_field_names_not_just_the_title(self, fake_client: FakeClient):
        """A layer called "Layer 0" can still obviously be parcel data."""
        fake_client.routes[self.LAYER] = {
            "name": "Layer 0",
            "fields": [{"name": "OWNER_NAME"}, {"name": "APN"}],
        }
        assert looks_like_parcel_layer(fake_client, self.LAYER) is True

    def test_returns_false_for_unrelated_layers(self, fake_client: FakeClient):
        fake_client.routes[self.LAYER] = {"name": "Trails", "fields": [{"name": "SURFACE"}]}
        assert looks_like_parcel_layer(fake_client, self.LAYER) is False

    def test_returns_false_when_the_layer_is_unreachable(self, fake_client: FakeClient):
        fake_client.routes[self.LAYER] = ArcGISError("HTTP 404")
        assert looks_like_parcel_layer(fake_client, self.LAYER) is False
