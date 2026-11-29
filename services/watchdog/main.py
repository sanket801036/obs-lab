"""watchdog -- the auto-restart agent.

This is the piece that turns monitoring into operations. It probes every
service's /health on a fixed interval and, after N consecutive failures,
restarts that container through the Docker Engine API and emails the on-call
address. On a plain VM the same job is done by systemd (Restart=on-failure)
plus a timer; this service exists so the behaviour is visible and tunable.

Two guard rails that matter, and that interviewers like to hear about:

  * a failure *threshold*, not a single bad probe. One dropped packet must
    never restart production.
  * a per-service *cooldown*. Without it a service that is broken on startup
    gets restarted forever, and your watchdog becomes the outage.

It also deliberately does NOT restart on a /ready failure. Not-ready means
"take me out of the load balancer", not "kill me" -- restarting a service that
is waiting on a dependency just hides the real problem.
"""
import json
import os
import threading
import time

import httpx
from prometheus_client import Counter, Gauge, Histogram

import dockerstats
from obslib import create_app, logstruct, metrics

SERVICE = "watchdog"
INTERVAL = int(os.getenv("WATCHDOG_INTERVAL_SECONDS", "15"))
TIMEOUT = float(os.getenv("WATCHDOG_TIMEOUT_SECONDS", "3"))
FAIL_THRESHOLD = int(os.getenv("WATCHDOG_FAIL_THRESHOLD", "3"))
COOLDOWN = int(os.getenv("WATCHDOG_COOLDOWN_SECONDS", "120"))
AUTO_RESTART = os.getenv("WATCHDOG_AUTO_RESTART", "true").lower() == "true"
DOCKER_SOCK = os.getenv("DOCKER_SOCKET", "/var/run/docker.sock")
NOTIFY_URL = os.getenv("NOTIFICATIONS_URL", "http://notifications:8000")
COMPOSE_PROJECT = os.getenv("COMPOSE_PROJECT_NAME", "obs-lab")

WATCHED = [
    s.strip()
    for s in os.getenv(
        "WATCHDOG_TARGETS",
        "api-gateway,auth,users,orders,inventory,payments,notifications,reports,search,scheduler",
    ).split(",")
    if s.strip()
]

log = logstruct.setup_logging()

PROBE_UP = Gauge(
    # Prefixed with watchdog_ on purpose: blackbox_exporter publishes its own
    # probe_success, and two different things sharing a metric name with
    # different label sets is how you end up with a dashboard that is quietly
    # averaging apples and oranges.
    "watchdog_probe_success", "1 if the last health probe succeeded",
    ["service", "target"], registry=metrics.REGISTRY,
)
PROBE_DURATION = Histogram(
    "watchdog_probe_duration_seconds", "Health probe latency",
    ["service", "target"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2, 3, 5, 10),
    registry=metrics.REGISTRY,
)
PROBE_FAILS = Gauge(
    "watchdog_probe_consecutive_failures", "Consecutive failed probes",
    ["service", "target"], registry=metrics.REGISTRY,
)
RESTARTS = Counter(
    "watchdog_restarts_total", "Container restarts performed by the watchdog",
    ["service", "target", "result"], registry=metrics.REGISTRY,
)

_docker = httpx.Client(transport=httpx.HTTPTransport(uds=DOCKER_SOCK), base_url="http://docker")
_http = httpx.Client(timeout=TIMEOUT)
_state: dict = {t: {"failures": 0, "last_restart": 0, "restarts": 0, "up": None} for t in WATCHED}


def _container_id(target: str) -> str | None:
    """Find the container for a compose service, by label -- not by name.

    Container names carry a project prefix and a replica suffix
    (obs-lab-orders-1), so matching on the compose label is the stable way.
    """
    try:
        filters = json.dumps(
            {
                "label": [
                    f"com.docker.compose.service={target}",
                    f"com.docker.compose.project={COMPOSE_PROJECT}",
                ]
            }
        )
        resp = _docker.get("/containers/json", params={"all": "true", "filters": filters})
        containers = resp.json()
        return containers[0]["Id"] if containers else None
    except Exception as exc:
        logstruct.log(log, "error", "docker lookup failed", target=target, error=str(exc))
        return None


def _notify(subject: str, body: str) -> None:
    try:
        _http.post(f"{NOTIFY_URL}/notify/sync", json={"subject": subject, "body": body}, timeout=10)
    except Exception as exc:
        metrics.DEP_ERRORS.labels(SERVICE, "notifications", "notify_sync").inc()
        logstruct.log(log, "error", "alert email failed", error=str(exc))


def restart(target: str, reason: str) -> bool:
    container = _container_id(target)
    if not container:
        RESTARTS.labels(SERVICE, target, "not_found").inc()
        logstruct.log(log, "error", "cannot restart: container not found", target=target)
        return False
    try:
        resp = _docker.post(f"/containers/{container}/restart", params={"t": "5"}, timeout=60)
        ok = resp.status_code in (204, 304)
    except Exception as exc:
        ok = False
        logstruct.log(log, "error", "restart call failed", target=target, error=str(exc))

    RESTARTS.labels(SERVICE, target, "success" if ok else "failure").inc()
    _state[target]["last_restart"] = time.time()
    _state[target]["restarts"] += 1
    logstruct.log(
        log, "critical" if not ok else "warning",
        "container restarted" if ok else "container restart failed",
        target=target, reason=reason, restart_count=_state[target]["restarts"],
        container_id=container[:12],
    )
    _notify(
        f"[WATCHDOG] {'restarted' if ok else 'FAILED to restart'} {target}",
        "\n".join(
            [
                f"Service:  {target}",
                f"Reason:   {reason}",
                f"Action:   docker restart ({'ok' if ok else 'failed'})",
                f"Restarts: {_state[target]['restarts']} since watchdog start",
                f"Time:     {time.strftime('%Y-%m-%d %H:%M:%SZ', time.gmtime())}",
                "",
                f"Runbook:  runbooks/service-down.md",
                f"Next:     docker compose logs --tail=200 {target}",
            ]
        ),
    )
    return ok


def probe(target: str) -> bool:
    started = time.perf_counter()
    try:
        resp = _http.get(f"http://{target}:8000/health")
        ok = resp.status_code == 200
        detail = f"status={resp.status_code}"
    except Exception as exc:
        ok = False
        detail = type(exc).__name__
    duration = time.perf_counter() - started

    PROBE_DURATION.labels(SERVICE, target).observe(duration)
    PROBE_UP.labels(SERVICE, target).set(1 if ok else 0)

    st = _state[target]
    was_up = st["up"]
    st["up"] = ok
    st["failures"] = 0 if ok else st["failures"] + 1
    PROBE_FAILS.labels(SERVICE, target).set(st["failures"])

    if not ok:
        logstruct.log(
            log, "error", "health probe failed", target=target, detail=detail,
            consecutive_failures=st["failures"], threshold=FAIL_THRESHOLD,
            probe_ms=round(duration * 1000, 1),
        )
    elif was_up is False:
        logstruct.log(log, "info", "service recovered", target=target)

    if not ok and st["failures"] >= FAIL_THRESHOLD:
        since_restart = time.time() - st["last_restart"]
        if not AUTO_RESTART:
            logstruct.log(log, "warning", "auto-restart disabled, not acting", target=target)
        elif since_restart < COOLDOWN:
            logstruct.log(
                log, "warning", "in cooldown, not restarting", target=target,
                seconds_since_restart=round(since_restart), cooldown=COOLDOWN,
            )
        else:
            restart(target, f"{st['failures']} consecutive failed /health probes ({detail})")
            st["failures"] = 0
            PROBE_FAILS.labels(SERVICE, target).set(0)
    return ok


def _loop() -> None:
    while True:
        for target in WATCHED:
            try:
                probe(target)
            except Exception as exc:
                logstruct.log(log, "error", "probe loop error", target=target, error=str(exc))
        time.sleep(INTERVAL)


def _docker_ok() -> bool:
    try:
        return _docker.get("/_ping", timeout=3).status_code == 200
    except Exception:
        return False


def _on_startup() -> None:
    threading.Thread(target=_loop, daemon=True).start()
    # per-container CPU/memory/restarts, labelled by compose service
    dockerstats.start(_docker, COMPOSE_PROJECT, INTERVAL)


app = create_app(
    ready_check=lambda: {"docker_socket": _docker_ok()},
    on_startup=_on_startup,
)


@app.get("/watchdog")
def state():
    return {
        "interval_seconds": INTERVAL,
        "fail_threshold": FAIL_THRESHOLD,
        "cooldown_seconds": COOLDOWN,
        "auto_restart": AUTO_RESTART,
        "docker_socket": DOCKER_SOCK,
        "targets": {
            t: {
                "up": st["up"],
                "consecutive_failures": st["failures"],
                "restarts": st["restarts"],
                "seconds_since_restart": (
                    round(time.time() - st["last_restart"]) if st["last_restart"] else None
                ),
            }
            for t, st in _state.items()
        },
    }


@app.post("/watchdog/probe")
def probe_now(target: str | None = None):
    targets = [target] if target else WATCHED
    unknown = [t for t in targets if t not in _state]
    if unknown:
        return {"error": f"unknown target(s) {unknown}", "known": WATCHED}
    return {"results": {t: probe(t) for t in targets}}


@app.post("/watchdog/restart")
def restart_now(target: str):
    """Manual restart through the same path the automation uses.

    Having one code path for manual and automatic action means the manual case
    is also logged, counted and emailed -- no silent fixes.
    """
    if target not in _state:
        return {"error": f"unknown target '{target}'", "known": WATCHED}
    return {"target": target, "restarted": restart(target, "manual request via API")}


@app.post("/watchdog/auto-restart")
def toggle(enabled: bool = True):
    global AUTO_RESTART
    AUTO_RESTART = enabled
    logstruct.log(log, "warning", "auto-restart toggled", enabled=enabled)
    return {"auto_restart": AUTO_RESTART}
