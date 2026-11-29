"""inventory -- read-heavy service with a Redis cache in front of Postgres.

Worth having in the lab because a cache gives you a second failure mode:
when Redis dies the service stays *up* and stays *correct*, it just gets slow
and hammers the database. Alerting on error rate alone misses it completely;
cache_hit_ratio and db latency catch it.
"""
import json
import os
import time

import redis
from fastapi import HTTPException
from prometheus_client import Counter

from obslib import create_app, db, logstruct, metrics

SERVICE = "inventory"
CACHE_TTL = int(os.getenv("CACHE_TTL_SECONDS", "30"))
log = logstruct.setup_logging()

rds = redis.Redis.from_url(
    os.getenv("REDIS_URL", "redis://redis:6379/0"), decode_responses=True,
    socket_connect_timeout=1, socket_timeout=1,
)

CACHE_OPS = Counter(
    "cache_operations_total", "Cache lookups by outcome",
    ["service", "cache", "outcome"], registry=metrics.REGISTRY,
)


def _cache_get(key: str):
    try:
        raw = rds.get(key)
    except Exception:
        CACHE_OPS.labels(SERVICE, "sku", "error").inc()
        metrics.DEP_ERRORS.labels(SERVICE, "redis", "get").inc()
        return None
    CACHE_OPS.labels(SERVICE, "sku", "hit" if raw else "miss").inc()
    return json.loads(raw) if raw else None


def _cache_set(key: str, value) -> None:
    try:
        rds.setex(key, CACHE_TTL, json.dumps(value, default=str))
    except Exception:
        metrics.DEP_ERRORS.labels(SERVICE, "redis", "setex").inc()


app = create_app(ready_check=lambda: {"postgres": db.ping()})


@app.get("/inventory/{sku}")
def get_stock(sku: str):
    key = f"inv:{sku}"
    cached = _cache_get(key)
    if cached:
        return {**cached, "source": "cache"}
    rows = db.query(
        "SELECT sku, name, on_hand, reserved, warehouse FROM inventory WHERE sku = %s",
        (sku,), operation="get_stock",
    )
    if not rows:
        raise HTTPException(404, "sku not found")
    _cache_set(key, rows[0])
    return {**rows[0], "source": "database"}


@app.get("/inventory")
def list_stock(page: int = 1, limit: int = 50, warehouse: str | None = None):
    limit = max(1, min(limit, 200))
    clause, params = "", []
    if warehouse:
        clause, params = "WHERE warehouse = %s", [warehouse]
    rows = db.query(
        f"SELECT sku, name, on_hand, reserved, warehouse FROM inventory {clause} "
        "ORDER BY sku LIMIT %s OFFSET %s",
        tuple(params) + (limit, (page - 1) * limit),
        operation="list_stock",
    )
    return {"page": page, "limit": limit, "items": rows}


@app.post("/inventory/{sku}/reserve")
def reserve(sku: str, qty: int = 1):
    started = time.perf_counter()
    rows = db.query(
        "UPDATE inventory SET reserved = reserved + %s WHERE sku = %s "
        "AND on_hand - reserved >= %s RETURNING sku, on_hand, reserved",
        (qty, sku, qty), operation="reserve_stock",
    )
    if not rows:
        logstruct.log(log, "warning", "reservation rejected", sku=sku, qty=qty)
        raise HTTPException(409, "insufficient stock")
    try:
        rds.delete(f"inv:{sku}")
    except Exception:
        metrics.DEP_ERRORS.labels(SERVICE, "redis", "delete").inc()
    metrics.DEP_LATENCY.labels(SERVICE, "postgres", "reserve_stock").observe(
        time.perf_counter() - started
    )
    return rows[0]
