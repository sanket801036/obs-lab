"""Prometheus metrics shared by every service.

Naming follows Prometheus convention: _total for counters, _seconds / _bytes
for base units. Keep label cardinality low: we label by route *template*
(/orders/{id}), never the raw path, or Prometheus memory blows up.
"""
import os
import time

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

SERVICE = os.getenv("SERVICE_NAME", "unknown")
VERSION = os.getenv("SERVICE_VERSION", "1.0.0")

REGISTRY = CollectorRegistry()

# ---------------------------------------------------------------- HTTP layer
HTTP_REQUESTS = Counter(
    "http_requests_total",
    "Total HTTP requests",
    ["service", "method", "route", "status"],
    registry=REGISTRY,
)

HTTP_LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency",
    ["service", "method", "route"],
    # buckets sit around our SLO (p95 < 500ms); defaults are too coarse for that
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0),
    registry=REGISTRY,
)

HTTP_RESPONSE_BYTES = Histogram(
    "http_response_size_bytes",
    "HTTP response body size",
    ["service", "route"],
    # up to 100MB: this is the metric that exposes the 40-50MB payload incident
    buckets=(1e3, 1e4, 1e5, 5e5, 1e6, 5e6, 1e7, 2e7, 5e7, 1e8),
    registry=REGISTRY,
)

HTTP_INFLIGHT = Gauge(
    "http_requests_inflight",
    "Requests currently being served",
    ["service"],
    registry=REGISTRY,
)

# ------------------------------------------------------------- service state
BUILD_INFO = Gauge(
    "app_build_info", "Build info (always 1)", ["service", "version"], registry=REGISTRY
)

SERVICE_READY = Gauge(
    "app_ready",
    "1 if the service passes its readiness check",
    ["service"],
    registry=REGISTRY,
)

START_TIME = Gauge(
    "app_start_time_seconds",
    "Unix start time of the process",
    ["service"],
    registry=REGISTRY,
)

# -------------------------------------------------------------- dependencies
DEP_LATENCY = Histogram(
    "dependency_request_duration_seconds",
    "Latency of calls out to a dependency (db, redis, another service)",
    ["service", "dependency", "operation"],
    buckets=(0.001, 0.005, 0.01, 0.05, 0.1, 0.5, 1.0, 5.0, 10.0, 30.0),
    registry=REGISTRY,
)

DEP_ERRORS = Counter(
    "dependency_errors_total",
    "Failed dependency calls",
    ["service", "dependency", "operation"],
    registry=REGISTRY,
)

DB_POOL_IN_USE = Gauge(
    "db_pool_connections_in_use",
    "Connections checked out of the pool",
    ["service"],
    registry=REGISTRY,
)

DB_POOL_MAX = Gauge(
    "db_pool_connections_max", "Pool max size", ["service"], registry=REGISTRY
)

# ----------------------------------------------------------- domain and jobs
JOB_RUNS = Counter(
    "job_runs_total",
    "Scheduled job executions",
    ["service", "job", "result"],
    registry=REGISTRY,
)

JOB_DURATION = Histogram(
    "job_duration_seconds",
    "Scheduled job duration",
    ["service", "job"],
    buckets=(0.1, 0.5, 1, 5, 10, 30, 60, 120, 300),
    registry=REGISTRY,
)

JOB_LAST_SUCCESS = Gauge(
    "job_last_success_timestamp_seconds",
    "Unix time of the last successful run of this job",
    ["service", "job"],
    registry=REGISTRY,
)

QUEUE_DEPTH = Gauge(
    "queue_depth", "Items waiting in a queue", ["service", "queue"], registry=REGISTRY
)

SLA_BREACHES = Counter(
    "sla_breaches_total",
    "Workflows that crossed their SLA deadline",
    ["service", "rule", "severity"],
    registry=REGISTRY,
)

# ------------------------------------------------------------------- chaos
CHAOS_ACTIVE = Gauge(
    "chaos_fault_active",
    "1 when a fault is injected into this service (lab-only metric)",
    ["service", "fault"],
    registry=REGISTRY,
)


def init(ready: bool = True) -> None:
    BUILD_INFO.labels(SERVICE, VERSION).set(1)
    SERVICE_READY.labels(SERVICE).set(1 if ready else 0)
    START_TIME.labels(SERVICE).set(time.time())
