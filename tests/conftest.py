"""Shared fixtures.

Network tests come in two flavours. Tests for :mod:`arcgis_harvester.client`
itself use the ``responses`` library so real ``requests`` machinery, status
codes, and headers are exercised. Everything above the client uses
:class:`FakeClient`, which swaps in canned JSON: those modules are being tested
for their handling of ArcGIS's data shapes, and routing that through a socket
layer would only make the tests slower and vaguer about what failed.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from arcgis_harvester.client import ArcGISError


class FakeClient:
    """Stands in for :class:`~arcgis_harvester.client.ArcGISClient`.

    Routes are matched by URL. A route value that is an exception is raised
    instead of returned, which is how failure paths get tested. Every call is
    recorded so tests can assert on the request parameters, not just the result.
    """

    def __init__(self, routes: dict[str, Any] | None = None):
        self.routes: dict[str, Any] = dict(routes or {})
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def get_json(self, url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self.calls.append((url, dict(params or {})))
        if url not in self.routes:
            raise ArcGISError(f"no route registered for {url}", url=url)
        result = self.routes[url]
        if isinstance(result, BaseException):
            raise result
        if callable(result):
            return result(params or {})
        return result

    def __enter__(self) -> FakeClient:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def close(self) -> None:
        return None

    def urls_called(self) -> list[str]:
        return [url for url, _ in self.calls]


@pytest.fixture
def fake_client() -> FakeClient:
    return FakeClient()


@pytest.fixture
def config_file(tmp_path: Path):
    """Write a minimal but valid states.json and return its path.

    Accepts overrides so a test can introduce exactly one defect and assert on
    the resulting error, rather than hand-building a whole document each time.
    """

    def _write(**overrides: Any) -> Path:
        document: dict[str, Any] = {
            "national_servers": [
                {
                    "crawl_root": "https://national.example.gov/arcgis/rest/services/soils",
                    "server_base": "https://national.example.gov/arcgis/rest/services",
                    "label": "NAT-Soils",
                    "description": "National soils",
                    "bbox_filter": True,
                }
            ],
            "states": {
                "SD": {
                    "name": "South Dakota",
                    "abbrev": "SD",
                    "bbox": [-104.06, 42.48, -96.44, 45.94],
                    "state_servers": [
                        {
                            "crawl_root": "https://sd.example.gov/arcgis/rest/services",
                            "server_base": None,
                            "label": "SD-GIS",
                            "description": "State portal",
                            "bbox_filter": False,
                        }
                    ],
                },
                "ND": {
                    "name": "North Dakota",
                    "abbrev": "ND",
                    "bbox": [-104.05, 45.94, -96.55, 49.0],
                    "state_servers": [],
                },
                "VA": {
                    "name": "Virginia",
                    "abbrev": "VA",
                    "bbox": [-83.68, 36.54, -75.24, 39.47],
                    "state_servers": [],
                },
                "WV": {
                    "name": "West Virginia",
                    "abbrev": "WV",
                    "bbox": [-82.64, 37.2, -77.72, 40.64],
                    "state_servers": [],
                },
            },
        }
        document.update(overrides)
        path = tmp_path / "states.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        return path

    return _write


def service_payload(
    *,
    services: Sequence[tuple[str, str]] = (),
    folders: Sequence[str] = (),
) -> dict:
    """Build a folder listing as an ArcGIS catalog endpoint returns it."""
    return {
        "currentVersion": 11.5,
        "folders": list(folders),
        "services": [{"name": name, "type": kind} for name, kind in services],
    }


def layers_payload(*layers: tuple[int, str], tables: Sequence[tuple[int, str]] = ()) -> dict:
    """Build a service descriptor listing feature layers and tables."""
    return {
        "layers": [{"id": i, "name": name, "type": "Feature Layer"} for i, name in layers],
        "tables": [{"id": i, "name": name, "type": "Table"} for i, name in tables],
    }


def geojson_features(count: int, *, start: int = 0) -> list[dict]:
    """Build ``count`` point features with sequential ids and coordinates."""
    return [
        {
            "type": "Feature",
            "properties": {"OBJECTID": start + i, "NAME": f"feature-{start + i}"},
            "geometry": {"type": "Point", "coordinates": [-100.0 + i * 0.01, 44.0]},
        }
        for i in range(count)
    ]
