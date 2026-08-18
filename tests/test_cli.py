"""Tests for the command line surface.

Exit codes matter here beyond tidiness: an interrupted harvest that exits 0 tells
a wrapping shell script or cron job that the dataset is complete when it is not.
"""

from __future__ import annotations

import pytest

from arcgis_harvester.cli import EXIT_INTERRUPTED, EXIT_OK, build_parser, main
from arcgis_harvester.harvest import HarvestStats


class TestParser:
    def test_a_subcommand_is_required(self):
        with pytest.raises(SystemExit):
            build_parser().parse_args([])

    def test_harvest_requires_a_state(self, capsys):
        with pytest.raises(SystemExit):
            build_parser().parse_args(["harvest"])
        assert "--state" in capsys.readouterr().err

    def test_network_flags_have_sensible_defaults(self):
        args = build_parser().parse_args(["harvest", "--state", "SD"])
        assert args.rate_limit > 0, "an unthrottled default would hammer public servers"
        assert args.max_attempts >= 2
        assert args.workers >= 1

    def test_skip_patterns_accumulate(self):
        args = build_parser().parse_args(
            ["harvest", "-s", "SD", "--skip-pattern", "Foo", "--skip-pattern", "Bar"]
        )
        assert args.skip_pattern == ["Foo", "Bar"]

    def test_categories_take_several_values(self):
        args = build_parser().parse_args(["harvest", "-s", "SD", "-c", "parcels", "plss"])
        assert args.categories == ["parcels", "plss"]

    def test_merge_defaults_to_parcels(self):
        assert build_parser().parse_args(["merge", "-s", "SD"]).category == "parcels"


class TestStatesCommand:
    def test_lists_every_configured_state(self, capsys):
        assert main(["states"]) == EXIT_OK
        out = capsys.readouterr().out
        assert "50 states configured" in out
        assert "South Dakota" in out and "Texas" in out

    def test_shows_detail_for_one_state(self, capsys):
        assert main(["states", "SD"]) == EXIT_OK
        out = capsys.readouterr().out
        assert "South Dakota (SD)" in out
        assert "sdgis.sd.gov" in out

    def test_accepts_a_full_name(self, capsys):
        assert main(["states", "South Dakota"]) == EXIT_OK
        assert "South Dakota (SD)" in capsys.readouterr().out

    def test_an_unknown_state_exits_non_zero_with_a_readable_message(self, capsys):
        assert main(["states", "Atlantis"]) != EXIT_OK
        assert "unknown state" in capsys.readouterr().err


class TestHarvestCommand:
    def test_an_unknown_category_is_rejected_before_any_request(self, capsys, monkeypatch):
        def no_network(*_args, **_kwargs):
            raise AssertionError("opened a connection before validating arguments")

        monkeypatch.setattr("arcgis_harvester.cli.ArcGISClient", no_network)
        assert main(["harvest", "--state", "SD", "--categories", "banana"]) != EXIT_OK
        assert "unknown categories: banana" in capsys.readouterr().err

    def test_dry_run_plans_without_writing(self, tmp_path, capsys, monkeypatch):
        from arcgis_harvester.catalog import Layer
        from arcgis_harvester.harvest import HarvestTask

        task = HarvestTask(
            layer=Layer("https://x.gov/rest/services/P/FeatureServer", 0, "Parcels"),
            category="parcels",
            bbox=None,
            server_label="SD-GIS",
            output_path=tmp_path / "parcels" / "P_0_Parcels.gpkg",
        )
        monkeypatch.setattr("arcgis_harvester.harvest.plan_harvest", lambda *a, **k: [task])
        monkeypatch.setattr(
            "arcgis_harvester.harvest.run_harvest",
            lambda *a, **k: pytest.fail("dry run downloaded something"),
        )

        code = main(["harvest", "-s", "SD", "-o", str(tmp_path), "--dry-run"])

        assert code == EXIT_OK
        assert "Dry run" in capsys.readouterr().out
        assert not (tmp_path / "parcels").exists()

    def test_the_plan_is_shown_before_the_confirmation_prompt(self, tmp_path, capsys, monkeypatch):
        monkeypatch.setattr("arcgis_harvester.harvest.plan_harvest", lambda *a, **k: [])
        main(["harvest", "-s", "SD", "-o", str(tmp_path), "--dry-run"])
        out = capsys.readouterr().out
        assert "HARVEST PLAN: South Dakota (SD)" in out
        assert "Rate limit" in out, "the plan should state how it will treat the servers"

    def test_a_state_without_a_portal_says_so(self, tmp_path, capsys, monkeypatch):
        monkeypatch.setattr("arcgis_harvester.harvest.plan_harvest", lambda *a, **k: [])
        main(["harvest", "-s", "TX", "-o", str(tmp_path), "--dry-run"])
        assert "No state-run server is configured for TX" in capsys.readouterr().out

    def test_declining_the_prompt_downloads_nothing(self, tmp_path, capsys, monkeypatch):
        from arcgis_harvester.catalog import Layer
        from arcgis_harvester.harvest import HarvestTask

        task = HarvestTask(
            layer=Layer("https://x.gov/rest/services/P/FeatureServer", 0, "Parcels"),
            category="parcels",
            bbox=None,
            server_label="SD-GIS",
            output_path=tmp_path / "parcels" / "P.gpkg",
        )
        monkeypatch.setattr("arcgis_harvester.harvest.plan_harvest", lambda *a, **k: [task])
        monkeypatch.setattr(
            "arcgis_harvester.harvest.run_harvest",
            lambda *a, **k: pytest.fail("started downloading after the user declined"),
        )
        monkeypatch.setattr("builtins.input", lambda _prompt="": "n")

        assert main(["harvest", "-s", "SD", "-o", str(tmp_path)]) == EXIT_OK
        assert "Cancelled" in capsys.readouterr().out

    def test_an_interrupted_run_exits_non_zero(self, tmp_path, monkeypatch):
        """A cron wrapper must be able to tell a partial harvest from a complete one."""
        from arcgis_harvester.catalog import Layer
        from arcgis_harvester.harvest import HarvestTask

        task = HarvestTask(
            layer=Layer("https://x.gov/rest/services/P/FeatureServer", 0, "Parcels"),
            category="parcels",
            bbox=None,
            server_label="SD-GIS",
            output_path=tmp_path / "parcels" / "P.gpkg",
        )
        monkeypatch.setattr("arcgis_harvester.harvest.plan_harvest", lambda *a, **k: [task])
        monkeypatch.setattr(
            "arcgis_harvester.harvest.run_harvest",
            lambda *a, **k: HarvestStats(saved=2, interrupted=True),
        )
        assert main(["harvest", "-s", "SD", "-o", str(tmp_path), "-y"]) == EXIT_INTERRUPTED

    def test_nothing_left_to_do_exits_zero(self, tmp_path, capsys, monkeypatch):
        monkeypatch.setattr("arcgis_harvester.harvest.plan_harvest", lambda *a, **k: [])
        assert main(["harvest", "-s", "SD", "-o", str(tmp_path), "-y"]) == EXIT_OK
        assert "already recorded as done" in capsys.readouterr().out

    def test_limit_truncates_the_queue(self, tmp_path, capsys, monkeypatch):
        from arcgis_harvester.catalog import Layer
        from arcgis_harvester.harvest import HarvestTask

        tasks = [
            HarvestTask(
                layer=Layer("https://x.gov/rest/services/P/FeatureServer", i, f"Parcels {i}"),
                category="parcels",
                bbox=None,
                server_label="SD-GIS",
                output_path=tmp_path / "parcels" / f"P_{i}.gpkg",
            )
            for i in range(10)
        ]
        monkeypatch.setattr("arcgis_harvester.harvest.plan_harvest", lambda *a, **k: tasks)
        main(["harvest", "-s", "SD", "-o", str(tmp_path), "--dry-run", "--limit", "3"])
        assert "QUEUED  3 layers" in capsys.readouterr().out


class TestProbeCommand:
    """The command you run against an unfamiliar server before trusting it."""

    ROOT = "https://gis.example.gov/arcgis/rest/services"

    @pytest.fixture
    def server(self, monkeypatch):
        """Serve a small catalog through the CLI's client factory."""
        from tests.conftest import FakeClient, layers_payload, service_payload

        client = FakeClient(
            {
                self.ROOT: service_payload(
                    services=[("DOR_Parcels", "FeatureServer"), ("Soils", "MapServer")]
                ),
                f"{self.ROOT}/DOR_Parcels/FeatureServer": layers_payload(
                    (0, "Tax Parcels"), (1, "Lots")
                ),
                f"{self.ROOT}/Soils/MapServer": layers_payload((0, "Soil Map Units")),
            }
        )
        monkeypatch.setattr("arcgis_harvester.cli._client", lambda _args: client)
        return client

    def test_summarises_the_catalog_by_category(self, server, capsys):
        assert main(["probe", self.ROOT]) == EXIT_OK
        out = capsys.readouterr().out
        assert "2 queryable services found" in out
        assert "3 feature layers across 2 services" in out
        assert "parcels" in out and "soils" in out

    def test_names_the_parcel_layers_it_found(self, server, capsys):
        main(["probe", self.ROOT])
        out = capsys.readouterr().out
        assert "Parcel layers:" in out
        assert "Tax Parcels" in out

    def test_limit_caps_how_many_services_are_inspected(self, server, capsys):
        main(["probe", self.ROOT, "--limit", "1"])
        out = capsys.readouterr().out
        assert "Inspecting the first 1" in out
        assert "across 1 services" in out

    def test_an_empty_server_reports_cleanly(self, monkeypatch, capsys):
        from tests.conftest import FakeClient, service_payload

        client = FakeClient({self.ROOT: service_payload()})
        monkeypatch.setattr("arcgis_harvester.cli._client", lambda _args: client)
        assert main(["probe", self.ROOT]) == EXIT_OK
        assert "0 queryable services found" in capsys.readouterr().out

    def test_an_unreachable_server_exits_non_zero_without_a_traceback(self, monkeypatch, capsys):
        from arcgis_harvester.client import ArcGISError
        from tests.conftest import FakeClient

        client = FakeClient({self.ROOT: ArcGISError("connection reset by peer")})
        monkeypatch.setattr("arcgis_harvester.cli._client", lambda _args: client)
        assert main(["probe", self.ROOT]) != EXIT_OK
        assert "connection reset by peer" in capsys.readouterr().err

    def test_check_parcels_falls_back_to_layer_metadata(self, monkeypatch, capsys):
        """A layer named "Layer 0" can still carry ownership fields."""
        from tests.conftest import FakeClient, layers_payload, service_payload

        service = f"{self.ROOT}/Mystery/FeatureServer"
        client = FakeClient(
            {
                self.ROOT: service_payload(services=[("Mystery", "FeatureServer")]),
                service: layers_payload((0, "Layer 0")),
                f"{service}/0": {"name": "Layer 0", "fields": [{"name": "OWNER_NAME"}]},
            }
        )
        monkeypatch.setattr("arcgis_harvester.cli._client", lambda _args: client)

        main(["probe", self.ROOT, "--check-parcels"])
        assert "metadata mentions ownership" in capsys.readouterr().out


class TestMergeCommand:
    def test_reports_a_missing_directory_without_a_traceback(self, tmp_path, capsys):
        code = main(["merge", "-s", "SD", "-i", str(tmp_path / "nope")])
        assert code != EXIT_OK
        assert "input directory not found" in capsys.readouterr().err


class TestInterrupt:
    def test_ctrl_c_at_the_top_level_exits_130(self, monkeypatch):
        monkeypatch.setattr(
            "arcgis_harvester.cli.load_config",
            lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt),
        )
        assert main(["states"]) == EXIT_INTERRUPTED
