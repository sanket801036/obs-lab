"""reports -- the innocent-looking second backend.

The real incident this models: the orders API started throwing errors at
roughly the same time every night. Orders had not been deployed. The cause was
*this* service -- a separate backend sharing the same Postgres -- running a
reporting job that took row locks on `orders` and held them while it
aggregated. Two independent codebases, one database, no shared on-call view.

The lesson worth saying out loud in an interview: when a service breaks and it
did not change, ask who *else* talks to its datastore.

Controls:
  POST /reports/jobs/nightly-rollup/run?rows=500&hold_seconds=45
  POST /reports/scheduler/enable?interval_seconds=120
  POST /reports/scheduler/disable
"""
import os
import threading
import time

from obslib import create_app, db, logstruct, metrics

SERVICE = "reports"
JOB = "nightly-rollup"
log = logstruct.setup_logging()

_scheduler = {
    "enabled": os.getenv("SCHEDULER_ENABLED", "false").lower() == "true",
    "interval_seconds": int(os.getenv("SCHEDULER_INTERVAL_SECONDS", "120")),
    "rows": int(os.getenv("SCHEDULER_LOCK_ROWS", "500")),
    "hold_seconds": int(os.getenv("SCHEDULER_HOLD_SECONDS", "45")),
    "runs": 0,
    "last_run": None,
}


def _run_rollup(rows: int, hold_seconds: int) -> dict:
    """Lock a block of orders, aggregate, hold the transaction open.

    The pg_sleep inside the transaction is the whole point: it is a stand-in
    for a genuinely slow aggregate that keeps its locks the entire time.
    """
    started = time.perf_counter()
    result = "success"
    locked = 0
    try:
        with db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM orders ORDER BY id LIMIT %s FOR UPDATE", (rows,)
                )
                locked = len(cur.fetchall())
                logstruct.log(
                    log, "info", "rollup holding row locks", job=JOB,
                    locked_rows=locked, hold_seconds=hold_seconds,
                )
                cur.execute("SELECT pg_sleep(%s)", (hold_seconds,))
                cur.execute(
                    "INSERT INTO report_rollups (report_date, orders_counted, revenue_cents) "
                    "SELECT current_date, count(*), coalesce(sum(amount_cents), 0) FROM orders "
                    "ON CONFLICT (report_date) DO UPDATE SET "
                    "orders_counted = EXCLUDED.orders_counted, "
                    "revenue_cents = EXCLUDED.revenue_cents, computed_at = now()"
                )
    except Exception as exc:
        result = "failure"
        logstruct.log(log, "error", "rollup failed", job=JOB, error=str(exc).strip())
    duration = time.perf_counter() - started
    metrics.JOB_RUNS.labels(SERVICE, JOB, result).inc()
    metrics.JOB_DURATION.labels(SERVICE, JOB).observe(duration)
    if result == "success":
        metrics.JOB_LAST_SUCCESS.labels(SERVICE, JOB).set(time.time())
    _scheduler["runs"] += 1
    _scheduler["last_run"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    logstruct.log(
        log, "info", "rollup finished", job=JOB, result=result,
        duration_s=round(duration, 2), locked_rows=locked,
    )
    return {"job": JOB, "result": result, "locked_rows": locked, "duration_s": round(duration, 2)}


def _scheduler_loop() -> None:
    while True:
        if _scheduler["enabled"]:
            _run_rollup(_scheduler["rows"], _scheduler["hold_seconds"])
            time.sleep(max(5, _scheduler["interval_seconds"]))
        else:
            time.sleep(5)


app = create_app(
    ready_check=lambda: {"postgres": db.ping()},
    on_startup=lambda: threading.Thread(target=_scheduler_loop, daemon=True).start(),
)


@app.get("/reports/rollups")
def rollups(limit: int = 30):
    return {
        "items": db.query(
            "SELECT report_date, orders_counted, revenue_cents, computed_at "
            "FROM report_rollups ORDER BY report_date DESC LIMIT %s",
            (min(limit, 365),),
            operation="list_rollups",
        )
    }


@app.get("/reports/scheduler")
def scheduler_state():
    return {k: v for k, v in _scheduler.items()}


@app.post("/reports/scheduler/enable")
def scheduler_enable(interval_seconds: int = 120, rows: int = 500, hold_seconds: int = 45):
    _scheduler.update(
        enabled=True, interval_seconds=interval_seconds, rows=rows,
        hold_seconds=hold_seconds,
    )
    logstruct.log(log, "warning", "scheduler enabled", **{k: v for k, v in _scheduler.items() if k != "last_run"})
    return scheduler_state()


@app.post("/reports/scheduler/disable")
def scheduler_disable():
    _scheduler["enabled"] = False
    logstruct.log(log, "info", "scheduler disabled")
    return scheduler_state()


@app.post("/reports/jobs/nightly-rollup/run")
def run_now(rows: int = 500, hold_seconds: int = 45):
    """Fire the job once, in the background, and return immediately."""
    threading.Thread(target=_run_rollup, args=(rows, hold_seconds), daemon=True).start()
    return {
        "started": True,
        "job": JOB,
        "rows": rows,
        "hold_seconds": hold_seconds,
        "note": "orders write path will now fail with lock timeouts",
    }


@app.get("/reports/db/locks")
def db_locks():
    """Who is holding what. The query you actually run during this incident."""
    return {
        "blocked": db.query(
            "SELECT a.pid, a.application_name, a.state, "
            "       left(a.query, 120) AS query, "
            "       a.wait_event_type, a.wait_event, "
            "       now() - a.query_start AS running_for, "
            "       cardinality(pg_blocking_pids(a.pid)) AS blocked_by_count, "
            "       pg_blocking_pids(a.pid) AS blocked_by "
            "FROM pg_stat_activity a "
            "WHERE a.datname = current_database() AND a.pid <> pg_backend_pid() "
            "ORDER BY running_for DESC NULLS LAST",
            operation="pg_stat_activity",
        )
    }
