"""scheduler -- the SLA monitoring and alerting engine.

Runs on a fixed tick and answers one question: which workflows have blown
through their deadline? Rules are data, not code, so an SLA can be changed
without a deploy. Every tick emits job metrics, so the engine itself is
monitored -- a silent scheduler is the classic undetected outage, and
job_last_success_timestamp_seconds is the metric that catches it:

    time() - job_last_success_timestamp_seconds{job="sla_scan"} > 300

Breaches are written to an audit table and pushed to notifications as email.
"""
import os
import threading
import time

import httpx

from obslib import create_app, db, logstruct, metrics

SERVICE = "scheduler"
TICK_SECONDS = int(os.getenv("SLA_TICK_SECONDS", "60"))
NOTIFY_URL = os.getenv("NOTIFICATIONS_URL", "http://notifications:8000")
DIGEST_HOUR_UTC = int(os.getenv("DIGEST_HOUR_UTC", "6"))
log = logstruct.setup_logging()

_state = {"ticks": 0, "last_tick": None, "last_breaches": 0, "enabled": True}


def _notify(subject: str, body: str) -> None:
    try:
        httpx.post(
            f"{NOTIFY_URL}/notify", json={"subject": subject, "body": body}, timeout=5
        )
    except Exception as exc:
        metrics.DEP_ERRORS.labels(SERVICE, "notifications", "notify").inc()
        logstruct.log(log, "error", "could not queue notification", error=str(exc))


def sla_scan() -> dict:
    """One pass of the engine. Pure function of the rules table + workflows."""
    started = time.perf_counter()
    result, breaches = "success", []
    try:
        rules = db.query(
            "SELECT id, name, workflow_type, threshold_minutes, severity "
            "FROM sla_rules WHERE enabled = true",
            operation="load_sla_rules",
        )
        for rule in rules:
            overdue = db.query(
                "SELECT id, workflow_type, reference, assigned_to, created_at, "
                "       round(extract(epoch from (now() - created_at)) / 60) AS age_minutes "
                "FROM workflows "
                "WHERE status = 'open' AND workflow_type = %s "
                "  AND created_at < now() - (%s || ' minutes')::interval "
                "ORDER BY created_at",
                (rule["workflow_type"], rule["threshold_minutes"]),
                operation="find_overdue",
            )
            for wf in overdue:
                metrics.SLA_BREACHES.labels(SERVICE, rule["name"], rule["severity"]).inc()
                db.query(
                    "INSERT INTO sla_breaches (rule_id, workflow_id, age_minutes, severity) "
                    "VALUES (%s, %s, %s, %s) ON CONFLICT (rule_id, workflow_id) DO NOTHING",
                    (rule["id"], wf["id"], wf["age_minutes"], rule["severity"]),
                    operation="record_breach", fetch=False,
                )
                breaches.append({**wf, "rule": rule["name"], "severity": rule["severity"]})

        if breaches:
            lines = [
                f"- {b['workflow_type']} {b['reference']} is {int(b['age_minutes'])}m old "
                f"(rule: {b['rule']}, severity: {b['severity']})"
                for b in breaches[:25]
            ]
            _notify(
                f"[SLA] {len(breaches)} workflow(s) breached SLA",
                "\n".join(lines) + ("\n..." if len(breaches) > 25 else ""),
            )
    except Exception as exc:
        result = "failure"
        logstruct.log(log, "error", "sla scan failed", error=str(exc).strip())

    duration = time.perf_counter() - started
    metrics.JOB_RUNS.labels(SERVICE, "sla_scan", result).inc()
    metrics.JOB_DURATION.labels(SERVICE, "sla_scan").observe(duration)
    if result == "success":
        metrics.JOB_LAST_SUCCESS.labels(SERVICE, "sla_scan").set(time.time())
    metrics.QUEUE_DEPTH.labels(SERVICE, "open_breaches").set(len(breaches))

    _state.update(
        ticks=_state["ticks"] + 1,
        last_tick=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        last_breaches=len(breaches),
    )
    logstruct.log(
        log, "warning" if breaches else "info", "sla scan complete",
        job="sla_scan", result=result, breaches=len(breaches),
        duration_s=round(duration, 3),
    )
    return {"result": result, "breaches": len(breaches), "detail": breaches}


def daily_digest() -> dict:
    started = time.perf_counter()
    rows = db.query(
        "SELECT r.name AS rule, b.severity, count(*) AS breaches "
        "FROM sla_breaches b JOIN sla_rules r ON r.id = b.rule_id "
        "WHERE b.detected_at > now() - interval '24 hours' "
        "GROUP BY r.name, b.severity ORDER BY breaches DESC",
        operation="digest_query",
    )
    body = "\n".join(f"- {r['rule']} ({r['severity']}): {r['breaches']}" for r in rows) or "No breaches in the last 24h."
    _notify("[SLA] Daily digest", body)
    metrics.JOB_RUNS.labels(SERVICE, "daily_digest", "success").inc()
    metrics.JOB_DURATION.labels(SERVICE, "daily_digest").observe(time.perf_counter() - started)
    metrics.JOB_LAST_SUCCESS.labels(SERVICE, "daily_digest").set(time.time())
    logstruct.log(log, "info", "digest sent", job="daily_digest", rules=len(rows))
    return {"rules": rows}


def _loop() -> None:
    last_digest_day = None
    while True:
        if _state["enabled"]:
            sla_scan()
            today = time.gmtime()
            if today.tm_hour == DIGEST_HOUR_UTC and last_digest_day != today.tm_yday:
                daily_digest()
                last_digest_day = today.tm_yday
        time.sleep(max(10, TICK_SECONDS))


app = create_app(
    ready_check=lambda: {"postgres": db.ping()},
    on_startup=lambda: threading.Thread(target=_loop, daemon=True).start(),
)


@app.get("/scheduler")
def state():
    return {**_state, "tick_seconds": TICK_SECONDS, "digest_hour_utc": DIGEST_HOUR_UTC}


@app.post("/scheduler/enable")
def enable():
    _state["enabled"] = True
    return state()


@app.post("/scheduler/disable")
def disable():
    """Stop the engine. Nothing breaks immediately -- that is the point.

    This is the drill for 'the job stopped running and no one noticed'. The
    SchedulerStalled alert should fire a few minutes later off
    job_last_success_timestamp_seconds, not off an error rate.
    """
    _state["enabled"] = False
    logstruct.log(log, "warning", "scheduler disabled", job="sla_scan")
    return state()


@app.post("/scheduler/jobs/sla-scan/run")
def run_scan():
    return sla_scan()


@app.post("/scheduler/jobs/daily-digest/run")
def run_digest():
    return daily_digest()


@app.get("/scheduler/rules")
def rules():
    return {
        "items": db.query(
            "SELECT id, name, workflow_type, threshold_minutes, severity, enabled "
            "FROM sla_rules ORDER BY id",
            operation="list_rules",
        )
    }


@app.get("/scheduler/breaches")
def breaches(limit: int = 50):
    return {
        "items": db.query(
            "SELECT b.id, r.name AS rule, b.workflow_id, b.age_minutes, b.severity, b.detected_at "
            "FROM sla_breaches b JOIN sla_rules r ON r.id = b.rule_id "
            "ORDER BY b.detected_at DESC LIMIT %s",
            (min(limit, 500),),
            operation="list_breaches",
        )
    }
