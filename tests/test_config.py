"""Tests for configuration loading, validation, and state resolution.

:class:`TestBundledConfig` runs against the real shipped ``states.json`` rather
than a fixture. A bounding box with its latitude and longitude transposed is
syntactically fine and produces a harvest of open ocean, so the shipped data is
worth asserting on directly.
"""

from __future__ import annotations

import json

import pytest

from arcgis_harvester.config import (
    ConfigError,
    default_config_path,
    load_config,
    resolve_state,
)


class TestBundledConfig:
    def test_every_state_loads_and_validates(self):
        states = load_config()
        assert len(states) == 50

    def test_bundled_file_is_where_packaging_expects_it(self):
        assert default_config_path().exists()

    def test_every_state_has_a_plausible_bounding_box(self):
        for spec in load_config().values():
            min_lon, min_lat, max_lon, max_lat = spec.bbox
            assert min_lon < max_lon, f"{spec.abbrev}: longitudes are transposed"
            assert min_lat < max_lat, f"{spec.abbrev}: latitudes are transposed"
            # A state spanning more than 55 degrees of longitude or 30 of
            # latitude means a digit went missing somewhere. Alaska is the widest
            # real case at roughly 49 degrees.
            assert max_lon - min_lon < 55, f"{spec.abbrev}: implausibly wide"
            assert max_lat - min_lat < 30, f"{spec.abbrev}: implausibly tall"

    def test_keys_and_abbreviations_agree(self):
        for key, spec in load_config().items():
            assert key == spec.abbrev == key.upper()

    def test_state_names_are_unique(self):
        names = [spec.name for spec in load_config().values()]
        assert len(names) == len(set(names))

    def test_national_servers_are_shared_by_every_state(self):
        states = load_config()
        labels = {
            spec.abbrev: tuple(server.label for server in spec.national_servers)
            for spec in states.values()
        }
        assert len(set(labels.values())) == 1, "states disagree about the national server list"
        assert labels["SD"], "no national servers configured"

    def test_national_servers_are_bbox_clipped(self):
        """Without a clip, every state would pull the whole country."""
        for server in load_config()["SD"].national_servers:
            assert server.bbox_filter, f"{server.label} would download nationwide data"

    def test_state_servers_are_not_bbox_clipped(self):
        """A state portal already holds only that state; clipping wastes work."""
        for server in load_config()["SD"].state_servers:
            assert not server.bbox_filter

    def test_subfolder_roots_declare_a_server_base(self):
        """Crawling a subfolder without a base produces doubled service paths."""
        for spec in load_config().values():
            for server in spec.servers:
                if server.server_base is None:
                    continue
                assert server.crawl_root.startswith(server.server_base.rstrip("/"))


class TestBboxValidation:
    def _load_with_bbox(self, config_file, bbox):
        path = config_file()
        document = json.loads(path.read_text())
        document["states"]["SD"]["bbox"] = bbox
        path.write_text(json.dumps(document))
        return load_config(path)

    def test_rejects_transposed_longitudes(self, config_file):
        with pytest.raises(ConfigError, match="ordered"):
            self._load_with_bbox(config_file, [-96.44, 42.48, -104.06, 45.94])

    def test_rejects_transposed_latitudes(self, config_file):
        with pytest.raises(ConfigError, match="ordered"):
            self._load_with_bbox(config_file, [-104.06, 45.94, -96.44, 42.48])

    def test_rejects_lat_lon_written_in_the_wrong_order(self, config_file):
        # The classic mistake: [lat, lon, lat, lon] instead of [lon, lat, lon, lat].
        with pytest.raises(ConfigError, match="outside the US range"):
            self._load_with_bbox(config_file, [42.48, -104.06, 45.94, -96.44])

    def test_rejects_the_wrong_number_of_values(self, config_file):
        with pytest.raises(ConfigError, match="4 numbers"):
            self._load_with_bbox(config_file, [-104.06, 42.48, -96.44])

    def test_rejects_non_numeric_values(self, config_file):
        with pytest.raises(ConfigError, match="must be numbers"):
            self._load_with_bbox(config_file, ["-104.06", "west", -96.44, 45.94])

    def test_rejects_coordinates_outside_the_united_states(self, config_file):
        with pytest.raises(ConfigError, match="outside the US range"):
            self._load_with_bbox(config_file, [2.0, 48.0, 3.0, 49.0])


class TestServerValidation:
    def _load_with_server(self, config_file, server):
        path = config_file()
        document = json.loads(path.read_text())
        document["states"]["SD"]["state_servers"] = [server]
        path.write_text(json.dumps(document))
        return load_config(path)

    def test_rejects_a_relative_crawl_root(self, config_file):
        with pytest.raises(ConfigError, match="absolute http"):
            self._load_with_server(config_file, {"crawl_root": "sd.example.gov", "label": "SD"})

    def test_rejects_a_missing_label(self, config_file):
        with pytest.raises(ConfigError, match="label is required"):
            self._load_with_server(config_file, {"crawl_root": "https://sd.example.gov/x"})

    def test_rejects_a_base_that_is_not_a_prefix_of_the_crawl_root(self, config_file):
        """The base must be an ancestor, or every built service URL is wrong."""
        with pytest.raises(ConfigError, match="not under server_base"):
            self._load_with_server(
                config_file,
                {
                    "crawl_root": "https://sd.example.gov/arcgis/rest/services/DOR",
                    "server_base": "https://other.example.gov/arcgis/rest/services",
                    "label": "SD",
                },
            )

    def test_accepts_a_valid_subfolder_server(self, config_file):
        states = self._load_with_server(
            config_file,
            {
                "crawl_root": "https://sd.example.gov/arcgis/rest/services/DOR",
                "server_base": "https://sd.example.gov/arcgis/rest/services",
                "label": "SD-DOR",
            },
        )
        assert states["SD"].state_servers[0].base == "https://sd.example.gov/arcgis/rest/services"

    def test_strips_a_trailing_slash_from_the_crawl_root(self, config_file):
        states = self._load_with_server(
            config_file,
            {"crawl_root": "https://sd.example.gov/arcgis/rest/services/", "label": "SD"},
        )
        assert states["SD"].state_servers[0].crawl_root.endswith("services")


class TestDocumentValidation:
    def test_reports_a_missing_file_by_path(self, tmp_path):
        with pytest.raises(ConfigError, match="not found"):
            load_config(tmp_path / "nope.json")

    def test_reports_the_line_of_a_json_syntax_error(self, tmp_path):
        path = tmp_path / "states.json"
        path.write_text('{\n  "states": {,\n}')
        with pytest.raises(ConfigError, match="invalid JSON at line"):
            load_config(path)

    def test_rejects_a_document_without_states(self, tmp_path):
        path = tmp_path / "states.json"
        path.write_text('{"national_servers": []}')
        with pytest.raises(ConfigError, match="'states' key"):
            load_config(path)

    def test_rejects_an_abbreviation_that_contradicts_its_key(self, config_file):
        path = config_file()
        document = json.loads(path.read_text())
        document["states"]["SD"]["abbrev"] = "ND"
        path.write_text(json.dumps(document))
        with pytest.raises(ConfigError, match="does not match its key"):
            load_config(path)


class TestStateResolution:
    @pytest.fixture
    def states(self, config_file):
        return load_config(config_file())

    def test_resolves_an_abbreviation(self, states):
        assert resolve_state(states, "SD").name == "South Dakota"

    def test_abbreviation_is_case_insensitive(self, states):
        assert resolve_state(states, "sd").abbrev == "SD"

    def test_resolves_a_full_name(self, states):
        assert resolve_state(states, "South Dakota").abbrev == "SD"

    def test_full_name_is_case_insensitive(self, states):
        assert resolve_state(states, "south dakota").abbrev == "SD"

    def test_tolerates_surrounding_whitespace(self, states):
        assert resolve_state(states, "  South Dakota  ").abbrev == "SD"

    def test_resolves_an_unambiguous_prefix(self, states):
        assert resolve_state(states, "South").abbrev == "SD"

    def test_an_exact_name_beats_a_substring_of_a_longer_one(self, states):
        """ "Virginia" is contained in "West Virginia"; the exact match must win."""
        assert resolve_state(states, "Virginia").abbrev == "VA"

    def test_an_ambiguous_partial_lists_the_candidates(self, states):
        with pytest.raises(ConfigError) as excinfo:
            resolve_state(states, "Dakota")
        message = str(excinfo.value)
        assert "ambiguous" in message
        assert "North Dakota (ND)" in message and "South Dakota (SD)" in message

    def test_an_unknown_state_lists_the_valid_abbreviations(self, states):
        with pytest.raises(ConfigError, match="unknown state"):
            resolve_state(states, "Atlantis")

    def test_an_empty_query_is_rejected(self, states):
        with pytest.raises(ConfigError, match="no state given"):
            resolve_state(states, "   ")


class TestStateSpec:
    def test_bbox_string_is_the_format_the_arcgis_api_expects(self, config_file):
        spec = load_config(config_file())["SD"]
        assert spec.bbox_str == "-104.06,42.48,-96.44,45.94"

    def test_state_servers_come_before_national_ones(self, config_file):
        """State portals hold the parcel data; query them before the fallbacks."""
        spec = load_config(config_file())["SD"]
        assert spec.servers[0].scope == "state"
        assert spec.servers[-1].scope == "national"

    def test_a_state_without_a_portal_still_has_national_servers(self, config_file):
        spec = load_config(config_file())["ND"]
        assert spec.state_servers == ()
        assert spec.national_servers
