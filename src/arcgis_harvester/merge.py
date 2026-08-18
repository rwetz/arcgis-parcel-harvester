"""Combine the GeoPackages in one category directory into a single file.

A harvest produces one file per source layer, which is right for provenance and
wrong for analysis. Merging gives a single statewide layer to load into QGIS or
PostGIS.

Two things make a naive ``pd.concat`` of GeoDataFrames incorrect, and both are
handled here:

*Coordinate reference systems.* ``concat`` keeps the values and drops the CRS
metadata. If one input is in a state plane projection, its coordinates end up
silently mixed with degrees in the same column. Inputs are reprojected to a
common CRS before concatenation.

*Geometry types.* A GeoPackage layer holds one geometry type. Concatenating
polygons with points produces a frame that the GPKG driver rejects halfway
through the write, after minutes of work. The mix is detected up front.
"""

from __future__ import annotations

import logging
from pathlib import Path

import geopandas as gpd
import pandas as pd

from arcgis_harvester.client import HarvesterError
from arcgis_harvester.download import OUTPUT_CRS

log = logging.getLogger(__name__)


class MergeError(HarvesterError):
    """The inputs cannot be combined into a single layer."""


def merge_files(
    files: list[Path], *, target_crs: str = OUTPUT_CRS, allow_mixed_geometry: bool = False
) -> gpd.GeoDataFrame:
    """Read and concatenate GeoPackages into one GeoDataFrame in ``target_crs``.

    Args:
        files: GeoPackages to combine. Unreadable files are logged and skipped.
        target_crs: CRS every input is reprojected to before concatenation.
        allow_mixed_geometry: Permit combining different geometry types. The
            result then has to be written to a format that tolerates a mixed
            layer; GeoPackage does not.

    Raises:
        MergeError: if nothing could be read, or if geometry types differ and
            ``allow_mixed_geometry`` is false.
    """
    frames: list[gpd.GeoDataFrame] = []
    for path in files:
        try:
            frame = gpd.read_file(path)
        except Exception as exc:  # driver errors are not a single exception type
            log.warning("skipping unreadable %s: %s", path.name, exc)
            continue
        if frame.empty:
            log.debug("skipping empty %s", path.name)
            continue
        if frame.crs is None:
            # Harvested files are always written in EPSG:4326; a missing CRS
            # means the file came from elsewhere. Assume rather than drop it,
            # but say so.
            log.warning("%s has no CRS; assuming %s", path.name, target_crs)
            frame = frame.set_crs(target_crs)
        elif frame.crs.to_string() != target_crs:
            log.info("reprojecting %s from %s", path.name, frame.crs.to_string())
            frame = frame.to_crs(target_crs)
        frames.append(frame)

    if not frames:
        raise MergeError("no readable, non-empty GeoPackages among the inputs")

    geometry_types = {str(value) for frame in frames for value in frame.geom_type.dropna().unique()}
    if len(geometry_types) > 1 and not allow_mixed_geometry:
        raise MergeError(
            f"inputs mix geometry types ({', '.join(sorted(geometry_types))}); "
            "merge one geometry type at a time, or pass --allow-mixed-geometry"
        )

    return gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs=target_crs)


def merge_category(
    input_dir: Path,
    output_base: Path,
    *,
    also_shapefile: bool = False,
    allow_mixed_geometry: bool = False,
) -> tuple[gpd.GeoDataFrame, list[Path]]:
    """Merge every ``.gpkg`` in ``input_dir`` and write the result.

    Args:
        input_dir: Directory of harvested GeoPackages.
        output_base: Output path without an extension.
        also_shapefile: Additionally write a Shapefile. Off by default because
            the format truncates field names to ten characters and cannot hold
            all the attributes an ArcGIS layer carries.

    Returns:
        The merged frame and the paths written.
    """
    if not input_dir.is_dir():
        raise MergeError(f"input directory not found: {input_dir}")

    # Leading-dot files are in-progress writes from harvest.write_geopackage that
    # a hard kill left behind. Path.glob matches them where a shell would not.
    files = sorted(p for p in input_dir.glob("*.gpkg") if not p.name.startswith("."))
    if not files:
        raise MergeError(f"no .gpkg files in {input_dir}")

    log.info("merging %d files from %s", len(files), input_dir)
    merged = merge_files(files, allow_mixed_geometry=allow_mixed_geometry)
    log.info("%s features after merge", f"{len(merged):,}")

    output_base.parent.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    # Append the extension rather than with_suffix(), which would eat the last
    # dotted segment of a name like "sd_parcels_v1.2".
    gpkg_path = output_base.with_name(f"{output_base.name}.gpkg")
    merged.to_file(gpkg_path, driver="GPKG")
    written.append(gpkg_path)

    if also_shapefile:
        shp_path = output_base.with_name(f"{output_base.name}.shp")
        merged.to_file(shp_path, driver="ESRI Shapefile")
        written.append(shp_path)

    return merged, written
