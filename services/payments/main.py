"""payments -- the service that fails because something *downstream* failed.

It calls inventory and orders over HTTP with a timeout and a bounded retry.
That makes it the right place to practise reading a dependency failure:
payments shows 5xx, but the cause is in another service's latency. Without
dependency_request_duration_seconds you would waste the first ten minutes of
the incident looking at the wrong service.
"""
import os
import time
import uuid

import httpx
from fastapi import HTTPException
from pydantic import BaseModel

from obslib import create_app, db, logstruct, metrics

SERVICE = "payments"
ORDERS_URL = os.getenv("ORDERS_URL", "http://orders:8000")
INVENTORY_URL = os.getenv("INVENTORY_URL", "http://inventory:8000")
TIMEOUT = float(os.getenv("DEPENDENCY_TIMEOUT_SECONDS", "3"))
RETRIES = int(os.getenv("DEPENDENCY_RETRIES", "2"))
log = logstruct.setup_logging()

client = httpx.Client(timeout=TIMEOUT)


def call(dependency: str, method: str, url: str, operation: str, **kw):
    """One HTTP call out, timed, retried and labelled."""
    last_exc = None
    for attempt in range(1, RETRIES + 2):
        started = time.perf_counter()
        try:
            resp = client.request(method, url, **kw)
            metrics.DEP_LATENCY.labels(SERVICE, dependency, operation).observe(
                time.perf_counter() - started
            )
            if resp.status_code >= 500:
                raise httpx.HTTPStatusError(
                    f"{dependency} returned {resp.status_code}",
                    request=resp.request, response=resp,
                )
            return resp
        except Exception as exc:
            last_exc = exc
            metrics.DEP_LATENCY.labels(SERVICE, dependency, operation).observe(
                time.perf_counter() - started
            )
            metrics.DEP_ERRORS.labels(SERVICE, dependency, operation).inc()
            logstruct.log(
                log, "warning", "dependency call failed", dependency=dependency,
                operation=operation, attempt=attempt, max_attempts=RETRIES + 1,
                error=str(exc), error_type=type(exc).__name__,
            )
            time.sleep(0.2 * attempt)  # linear backoff, deliberately simple
    raise HTTPException(502, f"{dependency} unavailable: {last_exc}")


app = create_app(ready_check=lambda: {"postgres": db.ping()})


class PaymentRequest(BaseModel):
    order_id: int
    amount_cents: int
    sku: str | None = None
    qty: int = 1


@app.post("/payments/charge")
def charge(body: PaymentRequest, request_id: str | None = None):
    request_id = request_id or uuid.uuid4().hex[:12]
    headers = {"x-request-id": request_id}

    order = call(
        "orders", "GET", f"{ORDERS_URL}/orders/{body.order_id}",
        "get_order", headers=headers,
    ).json()

    if body.sku:
        call(
            "inventory", "POST",
            f"{INVENTORY_URL}/inventory/{body.sku}/reserve?qty={body.qty}",
            "reserve_stock", headers=headers,
        )

    txn = db.query(
        "INSERT INTO payments (order_id, amount_cents, status, reference) "
        "VALUES (%s, %s, 'captured', %s) RETURNING id, status, reference, created_at",
        (body.order_id, body.amount_cents, request_id),
        operation="insert_payment",
    )[0]

    call(
        "orders", "POST",
        f"{ORDERS_URL}/orders/{body.order_id}/status?status=paid",
        "update_order_status", headers=headers,
    )

    logstruct.log(
        log, "info", "payment captured", request_id=request_id,
        order_id=body.order_id, amount_cents=body.amount_cents,
        payment_id=txn["id"], order_status_before=order.get("status"),
    )
    return {"payment": txn, "order_id": body.order_id, "request_id": request_id}


@app.get("/payments")
def list_payments(page: int = 1, limit: int = 50, order_id: int | None = None):
    limit = max(1, min(limit, 200))
    clause, params = "", []
    if order_id:
        clause, params = "WHERE order_id = %s", [order_id]
    return {
        "page": page,
        "items": db.query(
            f"SELECT id, order_id, amount_cents, status, reference, created_at "
            f"FROM payments {clause} ORDER BY id DESC LIMIT %s OFFSET %s",
            tuple(params) + (limit, (page - 1) * limit),
            operation="list_payments",
        ),
    }


@app.get("/payments/{payment_id}")
def get_payment(payment_id: int):
    rows = db.query(
        "SELECT id, order_id, amount_cents, status, reference, created_at "
        "FROM payments WHERE id = %s",
        (payment_id,), operation="get_payment",
    )
    if not rows:
        raise HTTPException(404, "payment not found")
    return rows[0]
