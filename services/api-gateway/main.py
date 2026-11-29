"""api-gateway -- the front door, and the place incidents get reported from.

It fans out to the backing services and stitches one response together. Two
properties make it the best starting point for any investigation:

  * it propagates x-request-id downstream, so one id ties the whole call chain
    together across services in Loki;
  * it records dependency latency per downstream service, so "the gateway is
    slow" immediately becomes "the gateway is slow *because of* inventory".

The aggregate call is deliberately sequential. One slow downstream service
drags the whole page down -- which is exactly the behaviour you want to be
able to explain, and the reason timeouts matter more than retries.
"""
import os
import time
import uuid

import httpx
from fastapi import Request
from fastapi.responses import JSONResponse

from obslib import create_app, logstruct, metrics

SERVICE = "api-gateway"
TIMEOUT = float(os.getenv("DEPENDENCY_TIMEOUT_SECONDS", "5"))
log = logstruct.setup_logging()

BACKENDS = {
    "auth": os.getenv("AUTH_URL", "http://auth:8000"),
    "users": os.getenv("USERS_URL", "http://users:8000"),
    "orders": os.getenv("ORDERS_URL", "http://orders:8000"),
    "inventory": os.getenv("INVENTORY_URL", "http://inventory:8000"),
    "payments": os.getenv("PAYMENTS_URL", "http://payments:8000"),
    "notifications": os.getenv("NOTIFICATIONS_URL", "http://notifications:8000"),
    "reports": os.getenv("REPORTS_URL", "http://reports:8000"),
    "search": os.getenv("SEARCH_URL", "http://search:8000"),
    "scheduler": os.getenv("SCHEDULER_URL", "http://scheduler:8000"),
}

client = httpx.Client(timeout=TIMEOUT)


def fetch(backend: str, path: str, request_id: str, operation: str | None = None):
    operation = operation or path.split("?")[0]
    url = BACKENDS[backend] + path
    started = time.perf_counter()
    try:
        resp = client.get(url, headers={"x-request-id": request_id})
        metrics.DEP_LATENCY.labels(SERVICE, backend, operation).observe(
            time.perf_counter() - started
        )
        if resp.status_code >= 400:
            metrics.DEP_ERRORS.labels(SERVICE, backend, operation).inc()
            return {"error": f"{backend} returned {resp.status_code}", "status": resp.status_code}
        return resp.json()
    except Exception as exc:
        metrics.DEP_LATENCY.labels(SERVICE, backend, operation).observe(
            time.perf_counter() - started
        )
        metrics.DEP_ERRORS.labels(SERVICE, backend, operation).inc()
        logstruct.log(
            log, "error", "downstream call failed", request_id=request_id,
            dependency=backend, operation=operation, error=str(exc),
            error_type=type(exc).__name__,
        )
        return {"error": f"{backend} unavailable", "detail": str(exc)}


app = create_app()


@app.get("/")
def root():
    return {
        "service": SERVICE,
        "backends": sorted(BACKENDS),
        "try": ["/api/dashboard", "/api/status", "/api/orders?page=1&limit=20"],
    }


@app.get("/api/dashboard")
def dashboard(request: Request):
    """Sequential fan-out: the screen users complain about."""
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    started = time.perf_counter()
    payload = {
        "orders": fetch("orders", "/orders?page=1&limit=20", request_id, "list_orders"),
        "order_stats": fetch("orders", "/orders/meta/stats", request_id, "order_stats"),
        "inventory": fetch("inventory", "/inventory?page=1&limit=20", request_id, "list_stock"),
        "users": fetch("users", "/users?page=1&limit=10", request_id, "list_users"),
        "sla": fetch("scheduler", "/scheduler/breaches?limit=10", request_id, "list_breaches"),
        "rollups": fetch("reports", "/reports/rollups?limit=5", request_id, "list_rollups"),
    }
    duration_ms = round((time.perf_counter() - started) * 1000, 1)
    slow = [k for k, v in payload.items() if isinstance(v, dict) and v.get("error")]
    logstruct.log(
        log, "warning" if slow else "info", "dashboard assembled",
        request_id=request_id, duration_ms=duration_ms, failed_sections=slow,
    )
    return {"request_id": request_id, "assembled_in_ms": duration_ms, "data": payload}


@app.get("/api/status")
def status(request: Request):
    """Health roll-up across every backend -- the first thing to open."""
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    results = {}
    for name, base in BACKENDS.items():
        started = time.perf_counter()
        try:
            resp = client.get(f"{base}/ready", headers={"x-request-id": request_id}, timeout=3)
            results[name] = {
                "ready": resp.status_code == 200,
                "status_code": resp.status_code,
                "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                "checks": resp.json().get("checks", {}),
            }
        except Exception as exc:
            results[name] = {
                "ready": False,
                "error": type(exc).__name__,
                "latency_ms": round((time.perf_counter() - started) * 1000, 1),
            }
        metrics.DEP_LATENCY.labels(SERVICE, name, "ready").observe(
            time.perf_counter() - started
        )
    down = [n for n, r in results.items() if not r["ready"]]
    return JSONResponse(
        {
            "request_id": request_id,
            "healthy": not down,
            "not_ready": down,
            "backends": results,
        },
        status_code=200 if not down else 503,
    )


@app.get("/api/orders")
def orders(request: Request, page: int = 1, limit: int = 20):
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    return fetch("orders", f"/orders?page={page}&limit={limit}", request_id, "list_orders")


@app.get("/api/search")
def search(request: Request, q: str, fuzzy: bool = False):
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    return fetch("search", f"/search?q={q}&fuzzy={str(fuzzy).lower()}", request_id, "search")


@app.get("/api/inventory/{sku}")
def inventory(request: Request, sku: str):
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    return fetch("inventory", f"/inventory/{sku}", request_id, "get_stock")
