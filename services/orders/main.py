"""orders -- carries the lab's headline incident.

The real incident this models: a list screen was slow and nobody could say why,
because CPU, memory and DB time all looked fine. The API was returning the
*entire* order history in one 40-50 MB JSON document. The server produced it
happily; the browser died parsing it.

Two shapes of the same endpoint are kept side by side on purpose:

  GET /orders                 the fix: page + limit, bounded response
  GET /orders/legacy/all      the bug: every order, every line item, no limit

and the `big_payload` fault makes /orders behave like the legacy one, so you
can watch a healthy dashboard turn bad without deploying anything.

What to look for in Grafana:
  histogram_quantile(0.95, sum(rate(http_response_size_bytes_bucket{
      service="orders"}[5m])) by (le))
  -- latency rises, CPU does not, response *size* is the smoking gun.
"""
from fastapi import HTTPException

from obslib import chaos, create_app, db, logstruct, metrics

SERVICE = "orders"
MAX_LIMIT = 200
log = logstruct.setup_logging()

app = create_app(ready_check=lambda: {"postgres": db.ping()})

_ORDER_COLS = (
    "o.id, o.user_id, o.status, o.amount_cents, o.currency, o.created_at, "
    "o.updated_at, o.notes"
)


def _with_items(orders: list) -> list:
    """Attach line items. This is what turns a big row count into a huge body."""
    if not orders:
        return orders
    ids = tuple(o["id"] for o in orders)
    items = db.query(
        "SELECT order_id, sku, name, qty, unit_price_cents, description "
        "FROM order_items WHERE order_id IN %s",
        (ids,),
        operation="list_order_items",
    )
    by_order: dict = {}
    for item in items:
        by_order.setdefault(item.pop("order_id"), []).append(item)
    for order in orders:
        order["items"] = by_order.get(order["id"], [])
    return orders


@app.get("/orders")
def list_orders(page: int = 1, limit: int = 50, status: str | None = None, user_id: int | None = None):
    """Paginated list -- the fixed version. Response stays in the tens of KB."""
    if chaos.get("big_payload"):
        log_fields = {"page": page, "limit": limit, "reason": "big_payload fault active"}
        logstruct.log(log, "warning", "pagination bypassed", **log_fields)
        return legacy_all_orders(status=status, user_id=user_id)

    limit = max(1, min(limit, MAX_LIMIT))
    where, params = [], []
    if status:
        where.append("o.status = %s")
        params.append(status)
    if user_id:
        where.append("o.user_id = %s")
        params.append(user_id)
    clause = ("WHERE " + " AND ".join(where)) if where else ""

    total = db.query(
        f"SELECT count(*) AS c FROM orders o {clause}", tuple(params),
        operation="count_orders",
    )[0]["c"]
    rows = db.query(
        f"SELECT {_ORDER_COLS} FROM orders o {clause} ORDER BY o.id DESC LIMIT %s OFFSET %s",
        tuple(params) + (limit, (page - 1) * limit),
        operation="list_orders",
    )
    return {
        "page": page,
        "limit": limit,
        "total": total,
        "pages": (total + limit - 1) // limit,
        "items": _with_items(rows),
    }


@app.get("/orders/legacy/all")
def legacy_all_orders(status: str | None = None, user_id: int | None = None):
    """The original endpoint, kept so the incident is reproducible on demand.

    No LIMIT. Every order with every line item, serialised into one response.
    Expect ~40-50 MB and a multi-second request.
    """
    where, params = [], []
    if status:
        where.append("o.status = %s")
        params.append(status)
    if user_id:
        where.append("o.user_id = %s")
        params.append(user_id)
    clause = ("WHERE " + " AND ".join(where)) if where else ""

    rows = db.query(
        f"SELECT {_ORDER_COLS} FROM orders o {clause} ORDER BY o.id DESC",
        tuple(params),
        operation="list_all_orders_unbounded",
    )
    logstruct.log(
        log, "warning", "unbounded query served", row_count=len(rows),
        endpoint="/orders/legacy/all",
    )
    return {"total": len(rows), "items": _with_items(rows)}


@app.get("/orders/{order_id}")
def get_order(order_id: int):
    rows = db.query(
        f"SELECT {_ORDER_COLS} FROM orders o WHERE o.id = %s", (order_id,),
        operation="get_order",
    )
    if not rows:
        raise HTTPException(404, "order not found")
    return _with_items(rows)[0]


@app.post("/orders/{order_id}/status")
def update_status(order_id: int, status: str = "shipped"):
    """Write path -- this is where the *second* incident surfaces.

    A different backend (the reports service) runs a nightly job against the
    same database and holds row locks on orders while it aggregates. When that
    job overlaps with normal traffic, this endpoint starts failing with lock
    timeouts. Nothing in the orders codebase changed; the errors look
    unexplained until you look at pg_locks and at who else talks to this DB.

    lock_timeout is set deliberately: without it the request hangs forever and
    you get a thread-pool exhaustion mystery instead of a clear error.
    """
    allowed = {"pending", "paid", "shipped", "delivered", "cancelled"}
    if status not in allowed:
        raise HTTPException(400, f"status must be one of {sorted(allowed)}")
    try:
        db.query("SET LOCAL lock_timeout = '3s'", operation="set_lock_timeout", fetch=False)
        rows = db.query(
            "UPDATE orders SET status = %s, updated_at = now() WHERE id = %s "
            "RETURNING id, status, updated_at",
            (status, order_id),
            operation="update_order_status",
        )
    except Exception as exc:
        # psycopg2 raises LockNotAvailable / QueryCanceled here
        logstruct.log(
            log, "error", "order status update failed", order_id=order_id,
            error=str(exc).strip(), error_type=type(exc).__name__,
            hint="check pg_locks and pg_stat_activity for another writer",
        )
        metrics.DEP_ERRORS.labels(SERVICE, "postgres", "update_order_status").inc()
        raise HTTPException(503, "could not update order, database row is locked")
    if not rows:
        raise HTTPException(404, "order not found")
    return rows[0]


@app.get("/orders/meta/stats")
def stats():
    """Aggregate over the whole table. Slow by nature -- good for cache talks."""
    rows = db.query(
        "SELECT status, count(*) AS orders, sum(amount_cents) AS revenue_cents "
        "FROM orders GROUP BY status ORDER BY status",
        operation="order_stats",
    )
    return {"by_status": rows}
