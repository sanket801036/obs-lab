"""FastAPI app factory: every service gets the same observability surface.

Endpoints every service exposes (the contract Prometheus, nginx, the watchdog
and Kubernetes all rely on):
    GET  /health   liveness  -- am I alive? cheap, no dependencies
    GET  /ready    readiness -- can I serve traffic? checks dependencies
    GET  /metrics  Prometheus scrape target
    GET  /chaos    which faults are active
    POST /chaos/{fault}?value=N   inject a fault
    DELETE /chaos  clear all faults
"""
import os
import random
import time
import uuid

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from . import chaos, logstruct, metrics

SERVICE = os.getenv("SERVICE_NAME", "unknown")
VERSION = os.getenv("SERVICE_VERSION", "1.0.0")

log = logstruct.setup_logging()


def _route_of(request: Request) -> str:
    """Route template, not the raw path -- keeps label cardinality bounded."""
    route = request.scope.get("route")
    return getattr(route, "path", None) or "unmatched"


def _setup_tracing(app: FastAPI) -> None:
    """Wire OpenTelemetry to Tempo, if an endpoint is configured."""
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    if not endpoint:
        return
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
            OTLPSpanExporter,
        )
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider = TracerProvider(
            resource=Resource.create({"service.name": SERVICE, "service.version": VERSION})
        )
        provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces"))
        )
        trace.set_tracer_provider(provider)
        FastAPIInstrumentor.instrument_app(app, excluded_urls="/metrics,/health,/ready")
        logstruct.log(log, "info", "tracing enabled", otlp_endpoint=endpoint)
    except Exception as exc:
        logstruct.log(log, "warning", "tracing setup failed", error=str(exc))


def create_app(ready_check=None, on_startup=None) -> FastAPI:
    app = FastAPI(title=SERVICE, version=VERSION)
    metrics.init()
    chaos.start_background()
    _setup_tracing(app)

    @app.middleware("http")
    async def observe(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        route_hint = request.url.path
        started = time.perf_counter()
        metrics.HTTP_INFLIGHT.labels(SERVICE).inc()
        try:
            faults = chaos.get_all()

            if faults.get("crash") and not route_hint.startswith(
                ("/health", "/ready", "/metrics", "/chaos")
            ):
                logstruct.log(log, "critical", "crash fault: exiting", request_id=request_id)
                os._exit(1)

            if faults.get("latency_ms") and not route_hint.startswith("/metrics"):
                time.sleep(int(faults["latency_ms"]) / 1000.0)

            if (
                float(faults.get("error_rate") or 0) > 0
                and not route_hint.startswith(("/health", "/ready", "/metrics", "/chaos"))
                and random.random() < float(faults["error_rate"])
            ):
                response = JSONResponse(
                    {"error": "internal server error", "request_id": request_id},
                    status_code=500,
                )
            else:
                response = await call_next(request)
        except Exception as exc:
            logstruct.log(
                log, "error", "unhandled exception", request_id=request_id,
                path=route_hint, error=str(exc), error_type=type(exc).__name__,
            )
            response = JSONResponse(
                {"error": "internal server error", "request_id": request_id},
                status_code=500,
            )

        duration = time.perf_counter() - started
        metrics.HTTP_INFLIGHT.labels(SERVICE).dec()
        route = _route_of(request)
        status = str(response.status_code)

        metrics.HTTP_REQUESTS.labels(SERVICE, request.method, route, status).inc()
        metrics.HTTP_LATENCY.labels(SERVICE, request.method, route).observe(duration)
        size = int(response.headers.get("content-length") or 0)
        if size:
            metrics.HTTP_RESPONSE_BYTES.labels(SERVICE, route).observe(size)

        response.headers["x-request-id"] = request_id
        response.headers["x-served-by"] = SERVICE

        if not route_hint.startswith(("/metrics", "/health", "/ready")):
            logstruct.log(
                log,
                "warning" if response.status_code >= 500 else "info",
                "request",
                request_id=request_id,
                method=request.method,
                path=route_hint,
                route=route,
                status=response.status_code,
                duration_ms=round(duration * 1000, 2),
                response_bytes=size,
            )
        return response

    @app.on_event("startup")
    def _startup() -> None:
        logstruct.log(log, "info", "service starting", version=VERSION, pid=os.getpid())
        if on_startup:
            try:
                on_startup()
            except Exception as exc:
                logstruct.log(log, "error", "startup hook failed", error=str(exc))

    @app.get("/health", include_in_schema=False)
    def health() -> Response:
        """Liveness: no dependencies. Only says 'the process is responsive'."""
        if chaos.get("unhealthy"):
            return JSONResponse({"status": "unhealthy", "service": SERVICE}, 503)
        return JSONResponse({"status": "ok", "service": SERVICE, "version": VERSION})

    @app.get("/ready", include_in_schema=False)
    def ready() -> Response:
        """Readiness: checks dependencies. A 503 here means 'take me out of LB'."""
        if chaos.get("not_ready"):
            metrics.SERVICE_READY.labels(SERVICE).set(0)
            return JSONResponse({"status": "not_ready", "service": SERVICE}, 503)
        checks = {}
        if ready_check:
            try:
                checks = ready_check() or {}
            except Exception as exc:
                checks = {"error": str(exc)}
        ok = all(v is True for v in checks.values()) if checks else True
        metrics.SERVICE_READY.labels(SERVICE).set(1 if ok else 0)
        return JSONResponse(
            {"status": "ready" if ok else "not_ready", "service": SERVICE, "checks": checks},
            200 if ok else 503,
        )

    @app.get("/metrics", include_in_schema=False)
    def prometheus_metrics() -> Response:
        return PlainTextResponse(
            generate_latest(metrics.REGISTRY), media_type=CONTENT_TYPE_LATEST
        )

    @app.get("/chaos", include_in_schema=False)
    def chaos_state() -> dict:
        state = chaos.get_all()
        return {"service": SERVICE, "faults": {k: v for k, v in state.items() if v}, "all": state}

    @app.post("/chaos/{fault}", include_in_schema=False)
    def chaos_set(fault: str, value: float = 1) -> Response:
        try:
            val = int(value) if float(value).is_integer() else float(value)
            state = chaos.set_fault(fault, val)
        except KeyError:
            return JSONResponse(
                {"error": f"unknown fault '{fault}'", "known": list(chaos.KNOWN_FAULTS)}, 400
            )
        logstruct.log(log, "warning", "fault injected", fault=fault, value=val)
        return JSONResponse({"service": SERVICE, "injected": {fault: val}, "all": state})

    @app.delete("/chaos", include_in_schema=False)
    def chaos_clear() -> dict:
        logstruct.log(log, "info", "all faults cleared")
        return {"service": SERVICE, "faults": chaos.clear()}

    return app
