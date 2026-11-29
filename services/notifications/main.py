"""notifications -- the email path, shared by the app and by Alertmanager.

Mail goes to MailHog (an SMTP sink with a web UI on :8025), so alert emails are
real SMTP but never leave the machine. A queue sits in front of the sender so
there is a backlog to alert on: queue_depth is the metric that tells you the
worker died, long before anyone notices a missing email.
"""
import os
import smtplib
import threading
import time
from email.message import EmailMessage

import redis
from pydantic import BaseModel

from obslib import create_app, logstruct, metrics

SERVICE = "notifications"
QUEUE = "notify:queue"
SMTP_HOST = os.getenv("SMTP_HOST", "mailhog")
SMTP_PORT = int(os.getenv("SMTP_PORT", "1025"))
MAIL_FROM = os.getenv("MAIL_FROM", "obs-lab@example.com")
MAIL_TO = os.getenv("MAIL_TO", "oncall@example.com")
WORKERS = int(os.getenv("NOTIFY_WORKERS", "1"))
log = logstruct.setup_logging()

rds = redis.Redis.from_url(
    os.getenv("REDIS_URL", "redis://redis:6379/0"), decode_responses=True,
    socket_connect_timeout=2, socket_timeout=2,
)


def send_email(subject: str, body: str, to: str | None = None) -> None:
    msg = EmailMessage()
    msg["From"] = MAIL_FROM
    msg["To"] = to or MAIL_TO
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as smtp:
        smtp.send_message(msg)


def _worker() -> None:
    while True:
        try:
            item = rds.blpop(QUEUE, timeout=5)
            metrics.QUEUE_DEPTH.labels(SERVICE, "email").set(rds.llen(QUEUE))
            if not item:
                continue
            subject, _, body = item[1].partition("\n")
            started = time.perf_counter()
            try:
                send_email(subject, body)
                metrics.JOB_RUNS.labels(SERVICE, "send_email", "success").inc()
                metrics.JOB_LAST_SUCCESS.labels(SERVICE, "send_email").set(time.time())
                logstruct.log(log, "info", "email sent", subject=subject, to=MAIL_TO)
            except Exception as exc:
                metrics.JOB_RUNS.labels(SERVICE, "send_email", "failure").inc()
                metrics.DEP_ERRORS.labels(SERVICE, "smtp", "send").inc()
                logstruct.log(
                    log, "error", "email send failed", subject=subject,
                    error=str(exc), error_type=type(exc).__name__,
                )
            metrics.JOB_DURATION.labels(SERVICE, "send_email").observe(
                time.perf_counter() - started
            )
        except Exception as exc:
            metrics.DEP_ERRORS.labels(SERVICE, "redis", "blpop").inc()
            logstruct.log(log, "error", "queue worker error", error=str(exc))
            time.sleep(2)


def _start_workers() -> None:
    for _ in range(WORKERS):
        threading.Thread(target=_worker, daemon=True).start()


def _redis_ok() -> bool:
    try:
        return bool(rds.ping())
    except Exception:
        return False


app = create_app(ready_check=lambda: {"redis": _redis_ok()}, on_startup=_start_workers)


class Notification(BaseModel):
    subject: str
    body: str = ""
    to: str | None = None


@app.post("/notify")
def enqueue(body: Notification):
    rds.rpush(QUEUE, f"{body.subject}\n{body.body}")
    depth = rds.llen(QUEUE)
    metrics.QUEUE_DEPTH.labels(SERVICE, "email").set(depth)
    return {"queued": True, "queue_depth": depth}


@app.post("/notify/sync")
def send_now(body: Notification):
    """Bypass the queue. Used by the watchdog, which cannot wait for a worker."""
    send_email(body.subject, body.body, body.to)
    logstruct.log(log, "info", "email sent (sync)", subject=body.subject)
    return {"sent": True}


@app.post("/alertmanager")
def alertmanager_webhook(payload: dict):
    """Receive Alertmanager webhooks and turn them into email + log lines.

    Keeping this here, instead of letting Alertmanager mail directly, means
    every alert also lands in Loki as structured JSON -- so you can graph
    'alerts fired per hour' from logs and spot a noisy rule.
    """
    alerts = payload.get("alerts", [])
    for alert in alerts:
        labels = alert.get("labels", {})
        ann = alert.get("annotations", {})
        subject = (
            f"[{alert.get('status', 'firing').upper()}] "
            f"{labels.get('severity', 'none')} - {labels.get('alertname', 'unknown')}"
            f" on {labels.get('service', labels.get('instance', 'n/a'))}"
        )
        body = "\n".join(
            [
                ann.get("summary", ""),
                "",
                ann.get("description", ""),
                "",
                f"Runbook: {ann.get('runbook_url', 'n/a')}",
                f"Started: {alert.get('startsAt', 'n/a')}",
                f"Labels:  {labels}",
            ]
        )
        rds.rpush(QUEUE, f"{subject}\n{body}")
        logstruct.log(
            log, "warning", "alert received", alertname=labels.get("alertname"),
            severity=labels.get("severity"), target_service=labels.get("service"),
            status=alert.get("status"),
        )
    metrics.QUEUE_DEPTH.labels(SERVICE, "email").set(rds.llen(QUEUE))
    return {"received": len(alerts)}


@app.get("/notify/queue")
def queue_depth():
    depth = rds.llen(QUEUE)
    metrics.QUEUE_DEPTH.labels(SERVICE, "email").set(depth)
    return {"queue": QUEUE, "depth": depth, "workers": WORKERS}
