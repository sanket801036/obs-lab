"""chaos-controller -- one API to break any service in the lab.

Why a service and not just a script: it lets `drill.py`, the scenario files,
PowerShell, Bash and curl all use the same control plane, and it records what
was injected so a drill can be scored and then cleanly reverted.

  GET  /targets                      which services can be broken
  GET  /state                        every active fault, everywhere
  POST /inject/{service}/{fault}?value=N
  DELETE /faults                     clear everything
  GET  /scenarios                    named, pre-built incidents
  POST /scenarios/{name}/start
  POST /scenarios/{name}/stop
"""
import os
import time

import httpx
from fastapi import HTTPException

from obslib import create_app, logstruct

SERVICE = "chaos-controller"
log = logstruct.setup_logging()

TARGETS = {
    name: f"http://{name}:8000"
    for name in os.getenv(
        "CHAOS_TARGETS",
        "api-gateway,auth,users,orders,inventory,payments,notifications,reports,search,scheduler",
    ).split(",")
}

client = httpx.Client(timeout=10)

SCENARIOS = {
    "oversized-payload": {
        "title": "Slow dashboard, idle CPU",
        "symptom": "The orders screen takes 10+ seconds. CPU and DB look fine.",
        "steps": [("orders", "big_payload", 1)],
        "teaches": "Alert on response size, not just latency and error rate.",
    },
    "shared-db-scheduler": {
        "title": "Unexplained 503s on a service that did not change",
        "symptom": "orders write path fails with lock timeouts in bursts.",
        "steps": [],
        "custom": "reports-scheduler",
        "teaches": "Ask who else writes to this database.",
    },
    "dependency-latency": {
        "title": "Gateway slow, one backend to blame",
        "symptom": "/api/dashboard p95 jumps; only inventory is affected.",
        "steps": [("inventory", "latency_ms", 2500)],
        "teaches": "Per-dependency latency turns a guess into a fact.",
    },
    "error-storm": {
        "title": "5xx spike on payments",
        "symptom": "Payments error rate goes to ~30%.",
        "steps": [("payments", "error_rate", 0.3)],
        "teaches": "Error-budget style alerting; ratio not absolute count.",
    },
    "memory-leak": {
        "title": "Service restarts every few hours",
        "symptom": "RSS climbs steadily, then the container is OOM killed.",
        "steps": [("search", "mem_leak_mb", 40)],
        "teaches": "Predict-ahead alerting with predict_linear().",
    },
    "cpu-saturation": {
        "title": "One service pegs the host",
        "symptom": "search CPU at 100%, latency up everywhere on the node.",
        "steps": [("search", "cpu_burn", 4)],
        "teaches": "Noisy neighbour; why CPU limits exist.",
    },
    "pool-exhaustion": {
        "title": "App slow, CPU idle, DB idle",
        "symptom": "orders requests queue; db_pool_connections_in_use is pinned.",
        "steps": [("orders", "pool_hog", 5)],
        "teaches": "Saturation is the fourth golden signal for a reason.",
    },
    "crash-loop": {
        "title": "Container restarting in a loop",
        "symptom": "auth flaps; restart count climbs; brief 502s at the gateway.",
        "steps": [("auth", "crash", 1)],
        "teaches": "Restart-rate alerting and why liveness probes can hide bugs.",
    },
    "silent-scheduler": {
        "title": "Nothing is broken, nothing is running",
        "symptom": "No errors anywhere. SLA emails simply stop.",
        "steps": [],
        "custom": "scheduler-off",
        "teaches": "Alert on absence: time() - last_success.",
    },
    "cache-outage": {
        "title": "Still correct, suddenly slow",
        "symptom": "inventory latency triples; DB QPS jumps; zero errors.",
        "steps": [("inventory", "latency_ms", 300)],
        "teaches": "Cache hit ratio belongs on the dashboard.",
    },
    "disk-filling": {
        "title": "Disk space running out",
        "symptom": "Free space falls fast on the shared volume.",
        "steps": [("reports", "disk_fill_mb", 400)],
        "teaches": "Rate-of-change alerts beat static thresholds.",
    },
    "readiness-flap": {
        "title": "Intermittent 502s through nginx",
        "symptom": "users drops out of the load balancer but stays alive.",
        "steps": [("users", "not_ready", 1)],
        "teaches": "Liveness vs readiness, and what each one causes.",
    },
}


app = create_app()


@app.get("/targets")
def targets():
    return {"targets": sorted(TARGETS), "faults": _known_faults()}


def _known_faults() -> list:
    from obslib import chaos

    return sorted(chaos.KNOWN_FAULTS)


@app.get("/state")
def state():
    """Every active fault across the estate. Run this before you start a drill."""
    out, active = {}, 0
    for name, base in TARGETS.items():
        try:
            data = client.get(f"{base}/chaos", timeout=3).json()
            faults = data.get("faults", {})
            out[name] = faults
            active += len(faults)
        except Exception as exc:
            out[name] = {"unreachable": type(exc).__name__}
    return {"active_fault_count": active, "services": out}


@app.post("/inject/{service}/{fault}")
def inject(service: str, fault: str, value: float = 1):
    if service not in TARGETS:
        raise HTTPException(404, f"unknown service '{service}'")
    try:
        resp = client.post(f"{TARGETS[service]}/chaos/{fault}?value={value}", timeout=5)
    except Exception as exc:
        raise HTTPException(502, f"{service} unreachable: {exc}")
    if resp.status_code >= 400:
        raise HTTPException(resp.status_code, resp.text)
    logstruct.log(log, "warning", "fault injected", target=service, fault=fault, value=value)
    return resp.json()


@app.delete("/faults")
def clear_all():
    cleared = {}
    for name, base in TARGETS.items():
        try:
            client.delete(f"{base}/chaos", timeout=5)
            cleared[name] = "cleared"
        except Exception as exc:
            cleared[name] = f"failed: {type(exc).__name__}"
    # scenario side effects that do not live in the chaos state
    for url, label in (
        ("http://reports:8000/reports/scheduler/disable", "reports-scheduler"),
        ("http://scheduler:8000/scheduler/enable", "sla-scheduler"),
    ):
        try:
            client.post(url, timeout=5)
            cleared[label] = "reset"
        except Exception as exc:
            cleared[label] = f"failed: {type(exc).__name__}"
    logstruct.log(log, "info", "all faults cleared")
    return {"cleared": cleared}


@app.get("/scenarios")
def scenarios():
    return {
        "count": len(SCENARIOS),
        "scenarios": {
            name: {k: v for k, v in body.items() if k != "steps"}
            for name, body in SCENARIOS.items()
        },
    }


@app.post("/scenarios/{name}/start")
def start_scenario(name: str):
    scenario = SCENARIOS.get(name)
    if not scenario:
        raise HTTPException(404, f"unknown scenario. known: {sorted(SCENARIOS)}")
    applied = []
    for service, fault, value in scenario["steps"]:
        inject(service, fault, value)
        applied.append({"service": service, "fault": fault, "value": value})

    custom = scenario.get("custom")
    if custom == "reports-scheduler":
        client.post(
            "http://reports:8000/reports/scheduler/enable"
            "?interval_seconds=90&rows=800&hold_seconds=60",
            timeout=5,
        )
        applied.append({"service": "reports", "fault": "nightly-rollup scheduler", "value": "on"})
    elif custom == "scheduler-off":
        client.post("http://scheduler:8000/scheduler/disable", timeout=5)
        applied.append({"service": "scheduler", "fault": "sla_scan stopped", "value": "off"})

    logstruct.log(log, "warning", "scenario started", scenario=name, steps=len(applied))
    return {
        "scenario": name,
        "title": scenario["title"],
        "symptom": scenario["symptom"],
        "applied": applied,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "hint": "Open Grafana. Do not read the answer file until you have a theory.",
    }


@app.post("/scenarios/{name}/stop")
def stop_scenario(name: str):
    if name not in SCENARIOS:
        raise HTTPException(404, f"unknown scenario. known: {sorted(SCENARIOS)}")
    return {"scenario": name, **clear_all()}
