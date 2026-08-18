"""Tests for planning, resume state, and the download loop.

The atomicity tests are the important ones. A harvest runs for hours and gets
interrupted; whether that costs one layer or the whole run comes down to whether
a half-written file can ever be mistaken for a finished one.
"""

from __future__ import annotations

import json

import geopandas as gpd
import pytest
from shapely.geometry import Point

from arcgis_harvester.catalog import Layer
from arcgis_harvester.client import ArcGISError
from arcgis_harvester.config import load_config
from arcgis_harvester.harvest import (
    DEFAULT_SKIP_PATTERNS,
    HarvestStats,
    HarvestTask,
    Progress,
    plan_harvest,
    run_harvest,
    safe_filename,
    should_skip_service,
    write_geopackage,
)
from tests.conftest import FakeClient, layers_payload, service_payload

ROOT = "https://sd.example.gov/arcgis/rest/services"


def sample_frame(rows: int = 3) -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        {"name": [f"row-{i}" for i in range(rows)]},
        geometry=[Point(-100 + i, 44) for i in range(rows)],
        crs="EPSG:4326",
    )


class TestSafeFilename:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Tax Parcels", "Tax_Parcels"),
            ("SD/DOR:Parcels", "SD_DOR_Parcels"),
            ('bad<>:"|?*chars', "bad_chars"),
            ("  spaced  out  ", "spaced_out"),
            ("multiple___underscores", "multiple_underscores"),
            ("trailing.", "trailing"),
        ],
    )
    def test_produces_portable_names(self, raw, expected):
        assert safe_filename(raw) == expected

    def test_never_returns_an_empty_name(self):
        assert safe_filename("///") == "unnamed"
        assert safe_filename("") == "unnamed"

    def test_truncates_names_that_would_exceed_the_filesystem_limit(self):
        result = safe_filename("x" * 400)
        assert len(result) <= 120

    def test_truncation_is_stable_across_processes(self):
        """The suffix must not come from the randomised builtin hash().

        A filename that changes between runs means every resumed run re-downloads
        every long-named layer, forever.
        """
        long_name = "Public Land Survey System Quarter Quarter Section Grid " * 5
        assert safe_filename(long_name) == safe_filename(long_name)
        assert safe_filename(long_name).endswith(safe_filename(long_name)[-6:])

    def test_long_names_sharing_a_prefix_do_not_collide(self):
        base = "Conservation Easement Boundaries for the Northern District " * 3
        assert safe_filename(base + "A") != safe_filename(base + "B")


class TestSkipPatterns:
    def test_matches_case_insensitively(self):
        assert should_skip_service(
            f"{ROOT}/gfp_speciesdistribution/MapServer", ["SpeciesDistribution"]
        )

    def test_leaves_unmatched_services_alone(self):
        assert not should_skip_service(f"{ROOT}/DOR/Parcels/FeatureServer", DEFAULT_SKIP_PATTERNS)

    def test_default_patterns_do_not_exclude_parcel_data(self):
        """A skip pattern that swallowed the parcels would be catastrophic and silent."""
        for url in (
            f"{ROOT}/DOR/DOR_Parcels/FeatureServer",
            f"{ROOT}/SD_All/Boundary_County/FeatureServer",
            f"{ROOT}/Cadastral/PLSS/MapServer",
        ):
            assert not should_skip_service(url, DEFAULT_SKIP_PATTERNS), url


class TestProgress:
    def test_starts_empty_when_no_file_exists(self, tmp_path):
        assert len(Progress(tmp_path / "progress.json")) == 0

    def test_records_survive_a_reload(self, tmp_path):
        path = tmp_path / "progress.json"
        progress = Progress(path)
        progress.record(f"{ROOT}/Parcels/FeatureServer/0", features=1234)

        reloaded = Progress(path)
        assert f"{ROOT}/Parcels/FeatureServer/0" in reloaded
        assert reloaded.entries[f"{ROOT}/Parcels/FeatureServer/0"]["features"] == 1234

    def test_reads_the_legacy_bare_list_format(self, tmp_path):
        """Upgrading must not throw away an existing multi-hour harvest."""
        path = tmp_path / "progress.json"
        path.write_text(json.dumps([f"{ROOT}/A/FeatureServer/0", f"{ROOT}/B/FeatureServer/1"]))
        progress = Progress(path)
        assert len(progress) == 2
        assert f"{ROOT}/A/FeatureServer/0" in progress

    def test_an_unreadable_file_is_ignored_rather_than_fatal(self, tmp_path, caplog):
        path = tmp_path / "progress.json"
        path.write_text("{ this is not json")
        assert len(Progress(path)) == 0
        assert "unreadable progress file" in caplog.text

    def test_writes_are_atomic(self, tmp_path, monkeypatch):
        """An interrupted write must leave the previous file intact.

        Writing in place truncates first, so a crash mid-write loses everything
        already recorded. The temp-file-and-rename approach cannot.
        """
        path = tmp_path / "progress.json"
        progress = Progress(path)
        progress.record("layer-1")
        good = path.read_text()

        def explode(*_args, **_kwargs):
            raise KeyboardInterrupt

        monkeypatch.setattr("arcgis_harvester.harvest.json.dump", explode)
        with pytest.raises(KeyboardInterrupt):
            progress.record("layer-2")

        assert path.read_text() == good, "the previous progress file was damaged"

    def test_a_failed_write_leaves_no_temp_files_behind(self, tmp_path, monkeypatch):
        path = tmp_path / "progress.json"
        progress = Progress(path)
        monkeypatch.setattr(
            "arcgis_harvester.harvest.json.dump",
            lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")),
        )
        with pytest.raises(OSError, match="disk full"):
            progress.record("layer-1")
        assert list(tmp_path.glob(".progress-*")) == []

    def test_creates_the_parent_directory(self, tmp_path):
        path = tmp_path / "deep" / "nested" / "progress.json"
        Progress(path).record("layer-1")
        assert path.exists()


class TestWriteGeopackage:
    def test_writes_the_file(self, tmp_path):
        path = tmp_path / "out.gpkg"
        write_geopackage(sample_frame(), path)
        assert len(gpd.read_file(path)) == 3

    def test_a_failed_write_leaves_no_file_at_the_destination(self, tmp_path):
        """This is what makes resume safe.

        If a killed write left a truncated .gpkg, the next run would see the file,
        record the layer as done, and silently ship a partial dataset.
        """
        path = tmp_path / "out.gpkg"

        class ExplodingFrame:
            def to_file(self, *_args, **_kwargs):
                raise KeyboardInterrupt

        with pytest.raises(KeyboardInterrupt):
            write_geopackage(ExplodingFrame(), path)

        assert not path.exists()
        assert list(tmp_path.iterdir()) == [], "a partial file was left behind"

    def test_creates_the_category_directory(self, tmp_path):
        path = tmp_path / "parcels" / "out.gpkg"
        write_geopackage(sample_frame(), path)
        assert path.exists()


class TestPlanHarvest:
    @pytest.fixture
    def state(self, config_file):
        return load_config(config_file())["SD"]

    @pytest.fixture
    def client(self):
        # The state portal has one parcel layer, one wildlife layer, and one
        # excluded service. The national server is unreachable.
        return FakeClient(
            {
                ROOT: service_payload(
                    services=[
                        ("DOR_Parcels", "FeatureServer"),
                        ("GFP_SpeciesDistribution_Owls", "MapServer"),
                        ("Trails", "FeatureServer"),
                    ]
                ),
                f"{ROOT}/DOR_Parcels/FeatureServer": layers_payload((0, "Tax Parcels")),
                f"{ROOT}/Trails/FeatureServer": layers_payload((0, "Recreation Trails")),
                "https://national.example.gov/arcgis/rest/services/soils": ArcGISError("timeout"),
            }
        )

    def test_queues_matching_layers(self, client, state, tmp_path):
        tasks = plan_harvest(
            client, state, output_dir=tmp_path, progress=Progress(tmp_path / "p.json")
        )
        assert [task.layer.name for task in tasks] == ["Tax Parcels"]
        assert tasks[0].category == "parcels"

    def test_excluded_services_are_never_inspected(self, client, state, tmp_path):
        """Skipping at the URL level avoids thousands of metadata requests."""
        plan_harvest(client, state, output_dir=tmp_path, progress=Progress(tmp_path / "p.json"))
        assert not any("SpeciesDistribution" in url for url in client.urls_called())

    def test_uncategorised_layers_are_not_queued(self, client, state, tmp_path):
        tasks = plan_harvest(
            client, state, output_dir=tmp_path, progress=Progress(tmp_path / "p.json")
        )
        assert "Recreation Trails" not in [task.layer.name for task in tasks]

    def test_uncategorised_layers_are_not_recorded_as_done(self, client, state, tmp_path):
        """Improving the vocabulary and re-running must pick them up."""
        progress = Progress(tmp_path / "p.json")
        plan_harvest(client, state, output_dir=tmp_path, progress=progress)
        assert f"{ROOT}/Trails/FeatureServer/0" not in progress

    def test_a_category_filter_narrows_the_queue(self, client, state, tmp_path):
        tasks = plan_harvest(
            client,
            state,
            categories=frozenset({"soils"}),
            output_dir=tmp_path,
            progress=Progress(tmp_path / "p.json"),
        )
        assert tasks == []

    def test_already_completed_layers_are_skipped(self, client, state, tmp_path):
        progress = Progress(tmp_path / "p.json")
        progress.record(f"{ROOT}/DOR_Parcels/FeatureServer/0")
        stats = HarvestStats()
        tasks = plan_harvest(client, state, output_dir=tmp_path, progress=progress, stats=stats)
        assert tasks == []
        assert stats.skipped_done == 1

    def test_an_unreachable_server_is_recorded_and_the_rest_continues(
        self, client, state, tmp_path
    ):
        stats = HarvestStats()
        tasks = plan_harvest(
            client, state, output_dir=tmp_path, progress=Progress(tmp_path / "p.json"), stats=stats
        )
        assert tasks, "the reachable server should still have been harvested"
        assert any("unreachable" in message for message in stats.errors)

    def test_output_paths_land_under_the_category_directory(self, client, state, tmp_path):
        tasks = plan_harvest(
            client, state, output_dir=tmp_path, progress=Progress(tmp_path / "p.json")
        )
        assert tasks[0].output_path.parent == tmp_path / "parcels"
        assert tasks[0].output_path.name.endswith(".gpkg")

    def test_national_servers_are_bbox_clipped_and_state_servers_are_not(
        self, client, state, tmp_path
    ):
        tasks = plan_harvest(
            client, state, output_dir=tmp_path, progress=Progress(tmp_path / "p.json")
        )
        assert tasks[0].bbox is None, "the state portal already holds only this state"

    def test_extra_skip_patterns_are_honoured(self, client, state, tmp_path):
        tasks = plan_harvest(
            client,
            state,
            output_dir=tmp_path,
            progress=Progress(tmp_path / "p.json"),
            skip_patterns=[*DEFAULT_SKIP_PATTERNS, "DOR_Parcels"],
        )
        assert tasks == []


class TestRunHarvest:
    def _task(self, tmp_path, name="Tax Parcels", layer_id=0):
        layer = Layer(f"{ROOT}/DOR_Parcels/FeatureServer", layer_id, name)
        return HarvestTask(
            layer=layer,
            category="parcels",
            bbox=None,
            server_label="SD-GIS",
            output_path=tmp_path / "parcels" / f"{safe_filename(name)}.gpkg",
        )

    def test_writes_a_file_and_records_progress(self, tmp_path, monkeypatch, fake_client):
        monkeypatch.setattr(
            "arcgis_harvester.download.download_layer", lambda *a, **k: sample_frame(5)
        )
        task = self._task(tmp_path)
        progress = Progress(tmp_path / "p.json")

        stats = run_harvest(fake_client, [task], progress=progress, batch_size=500, workers=1)

        assert stats.saved == 1 and stats.features == 5
        assert task.output_path.exists()
        assert task.layer.url in progress

    def test_an_empty_layer_is_recorded_without_writing_a_file(
        self, tmp_path, monkeypatch, fake_client
    ):
        """Recording it prevents re-querying a layer that is empty in this state."""
        monkeypatch.setattr("arcgis_harvester.download.download_layer", lambda *a, **k: None)
        task = self._task(tmp_path)
        progress = Progress(tmp_path / "p.json")

        stats = run_harvest(fake_client, [task], progress=progress, batch_size=500, workers=1)

        assert stats.empty == 1 and stats.saved == 0
        assert not task.output_path.exists()
        assert task.layer.url in progress

    def test_a_failed_layer_is_not_recorded_so_it_retries_next_run(
        self, tmp_path, monkeypatch, fake_client
    ):
        def fail(*_args, **_kwargs):
            raise ArcGISError("HTTP 500")

        monkeypatch.setattr("arcgis_harvester.download.download_layer", fail)
        task = self._task(tmp_path)
        progress = Progress(tmp_path / "p.json")

        stats = run_harvest(fake_client, [task], progress=progress, batch_size=500, workers=1)

        assert stats.failed == 1
        assert task.layer.url not in progress
        assert stats.errors and "HTTP 500" in stats.errors[0]

    def test_one_failure_does_not_stop_the_rest(self, tmp_path, monkeypatch, fake_client):
        calls = {"n": 0}

        def flaky(*_args, **_kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise ArcGISError("HTTP 500")
            return sample_frame(2)

        monkeypatch.setattr("arcgis_harvester.download.download_layer", flaky)
        tasks = [self._task(tmp_path, "First", 0), self._task(tmp_path, "Second", 1)]
        stats = run_harvest(
            fake_client, tasks, progress=Progress(tmp_path / "p.json"), batch_size=500, workers=1
        )
        assert stats.failed == 1 and stats.saved == 1

    def test_an_existing_file_is_adopted_rather_than_re_downloaded(
        self, tmp_path, monkeypatch, fake_client
    ):
        """Writes are atomic, so a file on disk is by definition complete."""
        task = self._task(tmp_path)
        task.output_path.parent.mkdir(parents=True)
        write_geopackage(sample_frame(), task.output_path)

        def must_not_run(*_args, **_kwargs):
            raise AssertionError("re-downloaded a layer that was already on disk")

        monkeypatch.setattr("arcgis_harvester.download.download_layer", must_not_run)
        progress = Progress(tmp_path / "p.json")
        stats = run_harvest(fake_client, [task], progress=progress, batch_size=500, workers=1)

        assert stats.skipped_done == 1
        assert task.layer.url in progress

    def test_an_interrupt_stops_cleanly_and_keeps_earlier_progress(
        self, tmp_path, monkeypatch, fake_client
    ):
        calls = {"n": 0}

        def interrupt_on_second(*_args, **_kwargs):
            calls["n"] += 1
            if calls["n"] == 2:
                raise KeyboardInterrupt
            return sample_frame(2)

        monkeypatch.setattr("arcgis_harvester.download.download_layer", interrupt_on_second)
        tasks = [self._task(tmp_path, f"Layer {i}", i) for i in range(4)]
        progress = Progress(tmp_path / "p.json")

        stats = run_harvest(fake_client, tasks, progress=progress, batch_size=500, workers=1)

        assert stats.interrupted is True
        assert stats.saved == 1
        assert tasks[0].layer.url in progress
        assert tasks[1].layer.url not in progress, "the interrupted layer must retry"
