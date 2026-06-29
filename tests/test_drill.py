"""Learner self-tests for Module 11 Drill.

These tests verify that the toy FastAPI service exposes Prometheus metrics,
updates the request counter after traffic, and adds X-Request-ID headers.
"""

import re

from fastapi.testclient import TestClient

from app import app


def _client():
    """Create a TestClient for the FastAPI app."""
    return TestClient(app)


def _drive_traffic(client):
    """Send the required traffic: 3 POST /echo calls and 2 GET /sum calls."""
    for i in range(3):
        resp = client.post("/echo", json={"message": f"hello {i}"})
        assert resp.status_code == 200

    for i in range(2):
        resp = client.get("/sum", params={"a": i, "b": i + 1})
        assert resp.status_code == 200


def _counter_value_for(metrics_text, path, status="200"):
    """Return requests_total value for a given path/status pair.

    Prometheus label order is not something we should depend on, so this parser
    checks whether both labels are present instead of assuming exact ordering.
    """
    pattern = re.compile(
        r'^requests_total\{(?P<labels>[^}]*)\}\s+(?P<value>[0-9.eE+-]+)',
        re.MULTILINE,
    )

    for match in pattern.finditer(metrics_text):
        labels = match.group("labels")
        if f'path="{path}"' in labels and f'status="{status}"' in labels:
            return float(match.group("value"))

    return 0.0


def test_metrics_endpoint_returns_200_after_traffic():
    """GET /metrics returns 200 after 3 calls to /echo and 2 calls to /sum."""
    client = _client()

    _drive_traffic(client)
    resp = client.get("/metrics")

    assert resp.status_code == 200


def test_metrics_body_contains_three_metric_families():
    """The /metrics body contains the required metric families."""
    client = _client()

    _drive_traffic(client)
    resp = client.get("/metrics")
    body = resp.text

    assert resp.status_code == 200
    assert "requests_total" in body
    assert "request_latency_seconds" in body
    assert "inflight_requests" in body


def test_echo_counter_has_expected_value():
    """After 3 calls to /echo, requests_total for /echo status 200 is >= 3."""
    client = _client()

    for i in range(3):
        resp = client.post("/echo", json={"message": f"counter check {i}"})
        assert resp.status_code == 200

    metrics = client.get("/metrics").text
    echo_count = _counter_value_for(metrics, "/echo", "200")

    assert echo_count >= 3


def test_x_request_id_header_set_on_every_non_metrics_response():
    """Every non-/metrics response carries a non-empty X-Request-ID header."""
    client = _client()

    responses = [
        client.post("/echo", json={"message": "hello"}),
        client.get("/sum", params={"a": 2, "b": 3}),
    ]

    for resp in responses:
        request_id = resp.headers.get("x-request-id")

        assert resp.status_code == 200
        assert request_id is not None
        assert request_id.strip() != ""
