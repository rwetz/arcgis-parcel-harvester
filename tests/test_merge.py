"""Tests for combining harvested GeoPackages.

The CRS test is the reason this module exists. ``pd.concat`` on GeoDataFrames
keeps the coordinate values and discards the CRS, so merging a layer in a state
plane projection with one in WGS84 produces a file whose geometry column mixes
feet and degrees. It writes without complaint and is wrong everywhere.
"""

from __future__ import annotations

import geopandas as gpd
import pytest
from shapely.geometry import Point, Polygon

from arcgis_harvester.merge import MergeError, merge_category, merge_files


def write_points(path, *, count=3, crs="EPSG:4326", offset=0.0):
    frame = gpd.GeoDataFrame(
        {"name": [f"p{offset}-{i}" for i in range(count)]},
        geometry=[Point(-100 + offset + i, 44) for i in range(count)],
        crs="EPSG:4326",
    ).to_crs(crs)
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_file(path, driver="GPKG", layer=path.stem)
    return path


def write_polygons(path, *, count=2):
    frame = gpd.GeoDataFrame(
        {"name": [f"poly-{i}" for i in range(count)]},
        geometry=[
            Polygon([(-100 + i, 44), (-99 + i, 44), (-99 + i, 45), (-100 + i, 45)])
            for i in range(count)
        ],
        crs="EPSG:4326",
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_file(path, driver="GPKG", layer=path.stem)
    return path


class TestMergeFiles:
    def test_concatenates_features(self, tmp_path):
        files = [
            write_points(tmp_path / "a.gpkg", count=3),
            write_points(tmp_path / "b.gpkg", count=2, offset=10),
        ]
        assert len(merge_files(files)) == 5

    def test_reprojects_inputs_to_a_common_crs(self, tmp_path):
        """Concatenating mixed projections silently mixes units in one column."""
        files = [
            write_points(tmp_path / "wgs84.gpkg", count=2),
            write_points(tmp_path / "utm.gpkg", count=2, crs="EPSG:32614"),
        ]
        merged = merge_files(files)
        assert merged.crs.to_string() == "EPSG:4326"
        # If the UTM file had been concatenated unprojected, its easting values
        # would be in the hundreds of thousands.
        assert merged.geometry.x.abs().max() < 180

    def test_skips_empty_inputs(self, tmp_path):
        empty = tmp_path / "empty.gpkg"
        gpd.GeoDataFrame({"name": []}, geometry=[], crs="EPSG:4326").to_file(
            empty, driver="GPKG", layer="empty"
        )
        files = [write_points(tmp_path / "a.gpkg", count=3), empty]
        assert len(merge_files(files)) == 3

    def test_skips_unreadable_inputs(self, tmp_path, caplog):
        broken = tmp_path / "broken.gpkg"
        broken.write_text("not a geopackage")
        files = [write_points(tmp_path / "a.gpkg", count=3), broken]
        assert len(merge_files(files)) == 3
        assert "unreadable" in caplog.text

    def test_raises_when_nothing_is_readable(self, tmp_path):
        broken = tmp_path / "broken.gpkg"
        broken.write_text("not a geopackage")
        with pytest.raises(MergeError, match="no readable"):
            merge_files([broken])

    def test_rejects_mixed_geometry_types_by_default(self, tmp_path):
        """GeoPackage holds one geometry type; the driver would fail mid-write."""
        files = [
            write_points(tmp_path / "points.gpkg"),
            write_polygons(tmp_path / "polys.gpkg"),
        ]
        with pytest.raises(MergeError, match="mix geometry types"):
            merge_files(files)

    def test_mixed_geometry_can_be_forced(self, tmp_path):
        files = [
            write_points(tmp_path / "points.gpkg", count=3),
            write_polygons(tmp_path / "polys.gpkg", count=2),
        ]
        assert len(merge_files(files, allow_mixed_geometry=True)) == 5


class TestMergeCategory:
    def test_writes_a_geopackage(self, tmp_path):
        source = tmp_path / "parcels"
        write_points(source / "a.gpkg", count=3)
        write_points(source / "b.gpkg", count=2, offset=10)

        merged, written = merge_category(source, tmp_path / "out" / "sd_parcels")

        assert len(merged) == 5
        assert written == [tmp_path / "out" / "sd_parcels.gpkg"]
        assert len(gpd.read_file(written[0])) == 5

    def test_shapefile_is_opt_in(self, tmp_path):
        """Shapefile truncates field names to ten characters, so it is not default."""
        source = tmp_path / "parcels"
        write_points(source / "a.gpkg")

        _merged, written = merge_category(
            source, tmp_path / "out" / "sd_parcels", also_shapefile=True
        )
        assert [path.suffix for path in written] == [".gpkg", ".shp"]

    def test_a_dotted_output_name_keeps_all_its_segments(self, tmp_path):
        """with_suffix() would turn "sd_parcels_v1.2" into "sd_parcels_v1.gpkg"."""
        source = tmp_path / "parcels"
        write_points(source / "a.gpkg")

        _merged, written = merge_category(source, tmp_path / "out" / "sd_parcels_v1.2")
        assert written[0].name == "sd_parcels_v1.2.gpkg"

    def test_ignores_leftover_partial_writes(self, tmp_path):
        """A hard kill can leave a hidden .part file that Path.glob would match."""
        source = tmp_path / "parcels"
        write_points(source / "a.gpkg", count=3)
        (source / ".b.part.gpkg").write_bytes(b"truncated garbage")

        merged, _written = merge_category(source, tmp_path / "out" / "sd_parcels")
        assert len(merged) == 3

    def test_reports_a_missing_directory(self, tmp_path):
        with pytest.raises(MergeError, match="input directory not found"):
            merge_category(tmp_path / "nope", tmp_path / "out")

    def test_reports_an_empty_directory(self, tmp_path):
        source = tmp_path / "parcels"
        source.mkdir()
        with pytest.raises(MergeError, match=r"no \.gpkg files"):
            merge_category(source, tmp_path / "out")

    def test_creates_the_output_directory(self, tmp_path):
        source = tmp_path / "parcels"
        write_points(source / "a.gpkg")
        _merged, written = merge_category(source, tmp_path / "deep" / "nested" / "out")
        assert written[0].exists()
