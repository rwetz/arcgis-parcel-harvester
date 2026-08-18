"""Tests for the HTTP client.

These go through real ``requests`` machinery with ``responses`` intercepting the
socket layer, because what is being tested is precisely the handling of status
codes, headers, and malformed bodies. ``time.sleep`` is patched out so retry
behaviour is asserted on the delays that *would* have been taken rather than by
actually taking them.
"""

from __future__ import annotations

import re

import pytest
import requests
import responses

from arcgis_harvester.client import (
    DEFAULT_USER_AGENT,
    MAX_BACKOFF,
    ArcGISClient,
    ArcGISError,
)

URL = "https://gis.example.gov/arcgis/rest/services"


@pytest.fixture
def client(monkeypatch):
    """A client with pacing and backoff sleeps removed, recording what it asked for."""
    slept: list[float] = []
    monkeypatch.setattr("arcgis_harvester.client.time.sleep", slept.append)
    instance = ArcGISClient(rate_limit=0, max_attempts=4)
    instance.slept = slept  # type: ignore[attr-defined]
    yield instance
    instance.close()


class TestSuccessfulRequests:
    @responses.activate
    def test_returns_the_decoded_body(self, client):
        responses.get(URL, json={"currentVersion": 11.5, "folders": ["DOR"]})
        assert client.get_json(URL)["folders"] == ["DOR"]

    @responses.activate
    def test_adds_f_json_by_default(self, client):
        responses.get(URL, json={})
        client.get_json(URL)
        assert responses.calls[0].request.params["f"] == "json"

    @responses.activate
    def test_does_not_override_an_explicit_format(self, client):
        # download.fetch_batch asks for geojson; the default must not clobber it.
        responses.get(URL, json={})
        client.get_json(URL, {"f": "geojson"})
        assert responses.calls[0].request.params["f"] == "geojson"

    @responses.activate
    def test_identifies_itself_honestly(self, client):
        responses.get(URL, json={})
        client.get_json(URL)
        agent = responses.calls[0].request.headers["User-Agent"]
        assert agent == DEFAULT_USER_AGENT
        assert "arcgis-parcel-harvester" in agent
        assert "Mozilla" not in agent

    def test_user_agent_is_overridable_by_environment(self, monkeypatch):
        monkeypatch.setenv("ARCGIS_HARVESTER_USER_AGENT", "county-research/2.0 (me@example.gov)")
        with ArcGISClient() as instance:
            assert instance.session.headers["User-Agent"] == "county-research/2.0 (me@example.gov)"

    def test_explicit_user_agent_beats_the_environment(self, monkeypatch):
        monkeypatch.setenv("ARCGIS_HARVESTER_USER_AGENT", "from-env/1.0")
        with ArcGISClient(user_agent="explicit/1.0") as instance:
            assert instance.session.headers["User-Agent"] == "explicit/1.0"


class TestArcGISErrorPayloads:
    """ArcGIS reports application errors in the body with a 200 status.

    Code that only checks the status code reads these as empty result sets, which
    is how a harvest silently produces zero features for a layer that is actually
    responding with "token required".
    """

    @responses.activate
    def test_raises_on_an_error_body_returned_with_http_200(self, client):
        responses.get(
            URL,
            status=200,
            json={"error": {"code": 400, "message": "Invalid URL", "details": ["Layer not found"]}},
        )
        with pytest.raises(ArcGISError) as excinfo:
            client.get_json(URL)
        assert "Layer not found" in str(excinfo.value)
        assert excinfo.value.code == 400

    @responses.activate
    def test_falls_back_to_message_when_details_are_absent(self, client):
        responses.get(URL, status=200, json={"error": {"code": 499, "message": "Token Required"}})
        with pytest.raises(ArcGISError, match="Token Required"):
            client.get_json(URL)

    @responses.activate
    def test_raises_on_an_html_body(self, client):
        # A login redirect or a WAF block page, not JSON.
        responses.get(
            URL,
            status=200,
            body="<html><body>Access denied</body></html>",
            content_type="text/html",
        )
        with pytest.raises(ArcGISError, match="expected JSON"):
            client.get_json(URL)

    @responses.activate
    def test_raises_on_a_json_array_body(self, client):
        responses.get(URL, status=200, json=[1, 2, 3])
        with pytest.raises(ArcGISError, match="expected a JSON object"):
            client.get_json(URL)


class TestRetries:
    @responses.activate
    def test_retries_a_500_and_succeeds(self, client):
        responses.get(URL, status=500)
        responses.get(URL, status=503)
        responses.get(URL, json={"ok": True})
        assert client.get_json(URL) == {"ok": True}
        assert len(responses.calls) == 3

    @responses.activate
    def test_retries_a_connection_error(self, client):
        responses.get(URL, body=requests.ConnectionError("connection reset by peer"))
        responses.get(URL, json={"ok": True})
        assert client.get_json(URL) == {"ok": True}

    @responses.activate
    def test_gives_up_after_max_attempts(self, client):
        for _ in range(4):
            responses.get(URL, status=503)
        with pytest.raises(ArcGISError, match="giving up after 4 attempts"):
            client.get_json(URL)
        assert len(responses.calls) == 4

    @responses.activate
    def test_does_not_retry_a_404(self, client):
        """A missing layer will still be missing on the fourth try."""
        responses.get(URL, status=404)
        with pytest.raises(ArcGISError) as excinfo:
            client.get_json(URL)
        assert excinfo.value.code == 404
        assert len(responses.calls) == 1

    @responses.activate
    def test_does_not_retry_a_403(self, client):
        responses.get(URL, status=403)
        with pytest.raises(ArcGISError):
            client.get_json(URL)
        assert len(responses.calls) == 1

    @responses.activate
    def test_backoff_grows_between_attempts(self, client):
        for _ in range(4):
            responses.get(URL, status=502)
        with pytest.raises(ArcGISError):
            client.get_json(URL)
        delays = client.slept
        assert len(delays) == 3
        assert delays == sorted(delays), f"backoff should not shrink: {delays}"
        assert all(delay <= MAX_BACKOFF for delay in delays)

    @responses.activate
    def test_honours_retry_after(self, client):
        responses.get(URL, status=429, headers={"Retry-After": "7"})
        responses.get(URL, json={"ok": True})
        client.get_json(URL)
        assert client.slept == [7.0]

    @responses.activate
    def test_caps_an_absurd_retry_after(self, client):
        """A server asking for an hour must not stall the whole harvest."""
        responses.get(URL, status=429, headers={"Retry-After": "3600"})
        responses.get(URL, json={"ok": True})
        client.get_json(URL)
        assert client.slept == [MAX_BACKOFF]

    @responses.activate
    def test_ignores_an_http_date_retry_after(self, client):
        responses.get(URL, status=503, headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"})
        responses.get(URL, json={"ok": True})
        client.get_json(URL)
        assert client.slept and client.slept[0] <= MAX_BACKOFF

    def test_rejects_a_nonsensical_attempt_count(self):
        with pytest.raises(ValueError, match="at least 1"):
            ArcGISClient(max_attempts=0)


class TestRateLimiting:
    def test_paces_requests_to_the_same_host(self, monkeypatch):
        slept: list[float] = []
        monkeypatch.setattr("arcgis_harvester.client.time.sleep", slept.append)
        clock = iter([0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
        monkeypatch.setattr("arcgis_harvester.client.time.monotonic", lambda: next(clock))

        with ArcGISClient(rate_limit=0.5) as client:
            client._throttle("https://a.example.gov/x")
            client._throttle("https://a.example.gov/y")

        assert slept == [0.5], "second request to the same host must wait out the interval"

    def test_does_not_pace_across_different_hosts(self, monkeypatch):
        slept: list[float] = []
        monkeypatch.setattr("arcgis_harvester.client.time.sleep", slept.append)
        monkeypatch.setattr("arcgis_harvester.client.time.monotonic", lambda: 0.0)

        with ArcGISClient(rate_limit=0.5) as client:
            client._throttle("https://a.example.gov/x")
            client._throttle("https://b.example.gov/y")

        assert slept == [], "a slow server must not throttle an unrelated one"

    def test_pacing_can_be_disabled(self, monkeypatch):
        slept: list[float] = []
        monkeypatch.setattr("arcgis_harvester.client.time.sleep", slept.append)
        with ArcGISClient(rate_limit=0) as client:
            for _ in range(5):
                client._throttle("https://a.example.gov/x")
        assert slept == []


class TestRequestConstruction:
    @responses.activate
    def test_passes_query_parameters_through(self, client):
        responses.get(re.compile(r"https://gis\.example\.gov/.*"), json={})
        client.get_json(f"{URL}/0/query", {"where": "1=1", "returnIdsOnly": "true"})
        params = responses.calls[0].request.params
        assert params["where"] == "1=1"
        assert params["returnIdsOnly"] == "true"

    @responses.activate
    def test_does_not_mutate_the_caller_parameters(self, client):
        responses.get(URL, json={})
        params = {"where": "1=1"}
        client.get_json(URL, params)
        assert params == {"where": "1=1"}, "client added f=json to the caller's dict"
