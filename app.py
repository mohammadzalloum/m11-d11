"""Toy FastAPI service for the Module 11 Core Skills Drill.

Two endpoints (POST /echo, GET /sum) on an in-memory app. Your job:

  1. Declare three Prometheus metrics at module scope (requests_total,
     request_latency_seconds, inflight_requests).
  2. Implement three ASGI middlewares (RequestId, StructuredLogging, Metrics)
     and add them to the app in the correct order.
  3. Mount /metrics via prometheus_client.make_asgi_app().

The published Drill page is the canonical task list. The autograder verifies
the metrics surface, header behavior, and a JSON log line is emitted.
"""

import contextvars
import json
import logging
import time
import uuid

from fastapi import FastAPI
from prometheus_client import Counter, Gauge, Histogram, make_asgi_app
from pydantic import BaseModel
from starlette.middleware.base import BaseHTTPMiddleware


# ---------------------------------------------------------------------------
# Prometheus metrics
# ---------------------------------------------------------------------------
# Counter: counts completed HTTP requests, grouped by path and status code.
requests_total = Counter(
    "requests_total",
    "Total HTTP requests",
    ["path", "status"],
)

# Histogram: records request latency in seconds, grouped by path.
# The assignment requires this exact bucket sequence, not DEFAULT_BUCKETS.
request_latency_seconds = Histogram(
    "request_latency_seconds",
    "Request latency in seconds",
    ["path"],
    buckets=[0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10],
)

# Gauge: tracks how many requests are currently being processed.
inflight_requests = Gauge(
    "inflight_requests",
    "In-flight requests",
)


# ---------------------------------------------------------------------------
# Request context
# ---------------------------------------------------------------------------
# ContextVar keeps the request id isolated per request, even if multiple
# requests are handled concurrently.
request_id_var = contextvars.ContextVar("request_id", default="")


# ---------------------------------------------------------------------------
# Middlewares
# ---------------------------------------------------------------------------
class RequestIdMiddleware(BaseHTTPMiddleware):
    """Generate a unique request id and attach it to every response."""

    async def dispatch(self, request, call_next):
        request_id = uuid.uuid4().hex
        token = request_id_var.set(request_id)

        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            # Reset the ContextVar so this request id cannot leak
            # into a later request.
            request_id_var.reset(token)


class StructuredLoggingMiddleware(BaseHTTPMiddleware):
    """Emit one JSON-formatted log line for each request."""

    async def dispatch(self, request, call_next):
        start = time.perf_counter()
        response = None

        try:
            response = await call_next(request)
            return response
        finally:
            latency_ms = (time.perf_counter() - start) * 1000
            status_code = response.status_code if response is not None else 500

            log_record = {
                "ts": time.time(),
                "level": "INFO",
                "request_id": request_id_var.get(),
                "path": request.url.path,
                "status": status_code,
                "latency_ms": round(latency_ms, 3),
            }

            # Use logging, not print, because the autograder captures logs
            # through pytest's caplog fixture.
            logging.getLogger("app").info(json.dumps(log_record))


class MetricsMiddleware(BaseHTTPMiddleware):
    """Update Prometheus metrics around each request."""

    async def dispatch(self, request, call_next):
        path = request.url.path
        start = time.perf_counter()
        response = None

        # Do not count the metrics scrape itself as an in-flight app request.
        # Otherwise /metrics will often report inflight_requests as 1.0 while
        # it is being scraped.
        track_inflight = not path.startswith("/metrics")

        if track_inflight:
            inflight_requests.inc()

        try:
            response = await call_next(request)
            return response
        finally:
            elapsed_seconds = time.perf_counter() - start
            status_code = response.status_code if response is not None else 500

            if track_inflight:
                inflight_requests.dec()

            requests_total.labels(
                path=path,
                status=str(status_code),
            ).inc()

            request_latency_seconds.labels(path=path).observe(elapsed_seconds)

class EchoRequest(BaseModel):
    message: str


app = FastAPI(title="M11 Drill — Toy FastAPI Service")


# ---------------------------------------------------------------------------
# Middleware wiring
# ---------------------------------------------------------------------------
# Starlette/FastAPI makes the last added middleware the outermost one.
# Runtime order:
# RequestIdMiddleware -> StructuredLoggingMiddleware -> MetricsMiddleware -> route
app.add_middleware(MetricsMiddleware)
app.add_middleware(StructuredLoggingMiddleware)
app.add_middleware(RequestIdMiddleware)


# ---------------------------------------------------------------------------
# Prometheus /metrics endpoint
# ---------------------------------------------------------------------------
# Mount Prometheus' ASGI app so monitoring tools can scrape metrics.
app.mount("/metrics", make_asgi_app())


# ---------------------------------------------------------------------------
# Endpoints (do not modify — these are what the autograder hits with traffic).
# ---------------------------------------------------------------------------


@app.post("/echo")
def echo(req: EchoRequest):
    return {"echo": req.message}


@app.get("/sum")
def sum_endpoint(a: int = 0, b: int = 0):
    return {"sum": a + b}