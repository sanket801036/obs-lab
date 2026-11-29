"""Per-container metrics, labelled by compose service.

Why this exists instead of just using cAdvisor: Docker Desktop stores images
with the containerd snapshotter, and in that configuration cAdvisor cannot
read Docker's own container labels. It still reports cgroup-level CPU and
memory, but every series comes back with an empty `name` and no
com.docker.compose.service label -- which makes it useless for a per-service
dashboard, however healthy the scrape target looks.

The Docker Engine API has the labels and the stats, and the watchdog already
holds a connection to it. So we read both from there and export metrics whose
`service` label matches the one the applications already use. One label
scheme across app, container and probe metrics means a dashboard variable
works everywhere.

On a normal Linux host cAdvisor is the right tool and this module is
redundant -- it is kept because "the standard tool does not work here" is a
real operational situation, and the answer is to know what the tool was
reading and read it yourself.

CPU is computed from deltas between our own polls rather than asking Docker
for a two-sample average: the streaming form of /stats blocks for a second or
more per container, which does not scale to 20 containers on a 15s loop.
"""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from prometheus_client import Counter, Gauge

from obslib import logstruct, metrics

SERVICE = "watchdog"
log = logstruct.setup_logging()

CPU_CORES = Gauge(
    "docker_container_cpu_cores", "CPU cores in use by the container",
    ["service", "container"], registry=metrics.REGISTRY,
)
MEM_BYTES = Gauge(
    "docker_container_memory_bytes", "Container working-set memory",
    ["service", "container"], registry=metrics.REGISTRY,
)
MEM_LIMIT = Gauge(
    "docker_container_memory_limit_bytes", "Container memory limit",
    ["service", "container"], registry=metrics.REGISTRY,
)
RESTARTS = Gauge(
    "docker_container_restart_count", "Restarts counted by Docker since creation",
    ["service", "container"], registry=metrics.REGISTRY,
)
RUNNING = Gauge(
    "docker_container_running", "1 if the container is running",
    ["service", "container"], registry=metrics.REGISTRY,
)
HEALTH = Gauge(
    "docker_container_health",
    "Docker healthcheck: 1 healthy, 0 unhealthy, 0.5 starting, -1 none",
    ["service", "container"], registry=metrics.REGISTRY,
)
STARTED = Gauge(
    "docker_container_started_at_seconds", "Unix time the container last started",
    ["service", "container"], registry=metrics.REGISTRY,
)
NET_RX = Counter(
    "docker_container_network_receive_bytes", "Bytes received by the container",
    ["service", "container"], registry=metrics.REGISTRY,
)
NET_TX = Counter(
    "docker_container_network_transmit_bytes", "Bytes sent by the container",
    ["service", "container"], registry=metrics.REGISTRY,
)

_prev: dict = {}
_net_prev: dict = {}


HEALTH_MAP = {"healthy": 1.0, "unhealthy": 0.0, "starting": 0.5, "none": -1.0}


def _iso_to_epoch(value: str) -> float:
    """Docker returns RFC3339 with nanoseconds, which datetime cannot parse."""
    if not value or value.startswith("0001"):
        return 0.0
    try:
        head, _, tail = value.partition(".")
        return time.mktime(time.strptime(head, "%Y-%m-%dT%H:%M:%S")) - time.timezone
    except Exception:
        return 0.0


def _collect_one(client, container: dict, project: str) -> None:
    labels = container.get("Labels") or {}
    if labels.get("com.docker.compose.project") != project:
        return
    svc = labels.get("com.docker.compose.service") or "unknown"
    name = (container.get("Names") or ["/?"])[0].lstrip("/")
    cid = container["Id"]

    RUNNING.labels(svc, name).set(1 if container.get("State") == "running" else 0)

    try:
        detail = client.get(f"/containers/{cid}/json", timeout=10).json()
        state = detail.get("State", {})
        RESTARTS.labels(svc, name).set(detail.get("RestartCount", 0))
        STARTED.labels(svc, name).set(_iso_to_epoch(state.get("StartedAt", "")))
        health = (state.get("Health") or {}).get("Status", "none")
        HEALTH.labels(svc, name).set(HEALTH_MAP.get(health, -1.0))
    except Exception as exc:
        logstruct.log(log, "warning", "container inspect failed", target=svc, error=str(exc))

    if container.get("State") != "running":
        CPU_CORES.labels(svc, name).set(0)
        MEM_BYTES.labels(svc, name).set(0)
        return

    try:
        # one-shot: return immediately with a single sample. Deltas are ours.
        stats = client.get(
            f"/containers/{cid}/stats", params={"stream": "false", "one-shot": "true"},
            timeout=10,
        ).json()
    except Exception as exc:
        logstruct.log(log, "warning", "container stats failed", target=svc, error=str(exc))
        return

    # ---- memory: working set is usage minus reclaimable page cache, which is
    # what the OOM killer actually accounts for. Plain `usage` includes cache
    # and makes every container look like it is about to die.
    mem = stats.get("memory_stats", {})
    inactive = (mem.get("stats") or {}).get("inactive_file", 0)
    usage = mem.get("usage", 0)
    MEM_BYTES.labels(svc, name).set(max(usage - inactive, 0))
    limit = mem.get("limit", 0)
    # an unset limit reads as the whole host's memory; report 0 instead so the
    # "memory against limit" panel does not quietly divide by the host size
    MEM_LIMIT.labels(svc, name).set(limit if 0 < limit < (1 << 45) else 0)

    # ---- cpu: cores = (container delta / system delta) * online cpus
    cpu = stats.get("cpu_stats", {})
    total = (cpu.get("cpu_usage") or {}).get("total_usage")
    system = cpu.get("system_cpu_usage")
    online = cpu.get("online_cpus") or 1
    if total is not None and system is not None:
        prev = _prev.get(cid)
        if prev:
            d_total, d_system = total - prev[0], system - prev[1]
            if d_system > 0 and d_total >= 0:
                CPU_CORES.labels(svc, name).set((d_total / d_system) * online)
        _prev[cid] = (total, system)

    # ---- network: Docker gives cumulative totals; Counter wants increments
    rx = sum(n.get("rx_bytes", 0) for n in (stats.get("networks") or {}).values())
    tx = sum(n.get("tx_bytes", 0) for n in (stats.get("networks") or {}).values())
    prev_net = _net_prev.get(cid)
    if prev_net:
        if rx >= prev_net[0]:
            NET_RX.labels(svc, name).inc(rx - prev_net[0])
        if tx >= prev_net[1]:
            NET_TX.labels(svc, name).inc(tx - prev_net[1])
    _net_prev[cid] = (rx, tx)


def _loop(client, project: str, interval: int) -> None:
    pool = ThreadPoolExecutor(max_workers=8)
    while True:
        started = time.perf_counter()
        try:
            filters = json.dumps({"label": [f"com.docker.compose.project={project}"]})
            containers = client.get(
                "/containers/json", params={"all": "true", "filters": filters}, timeout=15
            ).json()
            list(pool.map(lambda c: _collect_one(client, c, project), containers))
            metrics.JOB_RUNS.labels(SERVICE, "container_stats", "success").inc()
            metrics.JOB_LAST_SUCCESS.labels(SERVICE, "container_stats").set(time.time())
        except Exception as exc:
            metrics.JOB_RUNS.labels(SERVICE, "container_stats", "failure").inc()
            logstruct.log(log, "error", "container stats loop failed", error=str(exc))
        metrics.JOB_DURATION.labels(SERVICE, "container_stats").observe(
            time.perf_counter() - started
        )
        time.sleep(interval)


def start(client, project: str, interval: int = 15) -> None:
    threading.Thread(target=_loop, args=(client, project, interval), daemon=True).start()
