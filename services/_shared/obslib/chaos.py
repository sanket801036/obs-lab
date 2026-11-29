"""Fault injection.

This is what makes the lab useful: every service can be broken on demand in a
way that really shows up in metrics, logs and traces, so you practise finding
the root cause instead of only reading about it.

State lives in Redis, for two reasons:
  1. one chaos-controller call can break a service in another container;
  2. a restart does NOT clear the fault. A fault that heals on restart teaches
     the wrong lesson (restart-and-pray instead of root cause).
"""
import json
import os
import threading
import time

import redis

from . import metrics

SERVICE = os.getenv("SERVICE_NAME", "unknown")
REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")

KNOWN_FAULTS = {
    "latency_ms": 0,      # add this many ms to every request
    "error_rate": 0.0,    # fraction of requests that fail with 500
    "cpu_burn": 0,        # N threads spinning flat out
    "mem_leak_mb": 0,     # leak this many MB every minute
    "db_slow_ms": 0,      # make every query sleep this long, server-side
    "pool_hog": 0,        # hold N pool connections open and idle
    "unhealthy": 0,       # /health returns 503 -> watchdog restarts us
    "not_ready": 0,       # /ready returns 503 -> load balancer drops us
    "big_payload": 0,     # ignore pagination, return the whole table
    "disk_fill_mb": 0,    # write this much junk into the data volume (one-shot)
    "crash": 0,           # exit(1) on next request -> docker restart loop
}

_KEY = "chaos:" + SERVICE
_leaked: list = []
_lock = threading.Lock()

# One client for the process, with a connection pool behind it.
#
# The first version of this module called redis.Redis.from_url() inside
# get_all(), and get_all() runs on every request. That is a new TCP connection
# and a blocking round trip per request, executed inside an async middleware --
# so the event loop stopped on every call and the whole service serialised on
# Redis. Under 12 req/s the p95 went from 0.18s to 2.5s, and /health started
# timing out, which made the watchdog restart healthy services.
#
# Two fixes, both necessary:
#   1. this shared pooled client, instead of a connection per call;
#   2. the cache below, so the request path does no I/O at all.
_client_singleton = redis.Redis.from_url(
    REDIS_URL,
    socket_connect_timeout=1,
    socket_timeout=1,
    decode_responses=True,
    max_connections=8,
    health_check_interval=30,
)

# Fault state is read on every request, and it changes about once an hour (when
# you inject something). Polling it from Redis per request is the wrong trade:
# a background thread refreshes this every REFRESH_SECONDS and the hot path
# reads memory. A fault takes up to a second to take effect, which is
# irrelevant for a fault you injected by hand.
REFRESH_SECONDS = float(os.getenv("CHAOS_REFRESH_SECONDS", "1.0"))
_cache: dict = {"state": dict(KNOWN_FAULTS), "fetched_at": 0.0}


def _client() -> redis.Redis:
    return _client_singleton


def refresh() -> dict:
    """Read Redis and update the cache and the gauges. Background thread only."""
    state = dict(KNOWN_FAULTS)
    try:
        raw = _client_singleton.get(_KEY)
        if raw:
            stored = json.loads(raw)
            state.update({k: v for k, v in stored.items() if k in KNOWN_FAULTS})
    except Exception:
        # Redis being down must not take the service down: fail open, no faults.
        pass
    _cache["state"] = state
    _cache["fetched_at"] = time.monotonic()
    for fault, value in state.items():
        metrics.CHAOS_ACTIVE.labels(SERVICE, fault).set(1 if value else 0)
    return state


def get_all() -> dict:
    """Current fault state. Reads memory -- safe to call on every request.

    Falls back to a synchronous refresh only if the background thread has
    never run or has been dead for a while, so a missing refresher degrades
    into the old slow-but-correct behaviour instead of serving stale state
    forever.
    """
    age = time.monotonic() - _cache["fetched_at"]
    if age > max(REFRESH_SECONDS * 10, 10):
        return refresh()
    return _cache["state"]


def get(fault: str):
    return get_all().get(fault, KNOWN_FAULTS.get(fault))


def set_fault(fault: str, value) -> dict:
    if fault not in KNOWN_FAULTS:
        raise KeyError(fault)
    state = dict(get_all())
    state[fault] = value
    _client_singleton.set(_KEY, json.dumps(state))
    # update the cache here rather than waiting for the next refresh, so the
    # POST response and the very next request agree with what was just asked for
    _cache["state"] = state
    _cache["fetched_at"] = time.monotonic()
    metrics.CHAOS_ACTIVE.labels(SERVICE, fault).set(1 if value else 0)
    return state


def clear() -> dict:
    try:
        _client_singleton.delete(_KEY)
    except Exception:
        pass
    with _lock:
        _leaked.clear()
    cleared = dict(KNOWN_FAULTS)
    _cache["state"] = cleared
    _cache["fetched_at"] = time.monotonic()
    for fault in cleared:
        metrics.CHAOS_ACTIVE.labels(SERVICE, fault).set(0)
    return cleared


def _burn_cpu(stop: threading.Event) -> None:
    x = 0
    while not stop.is_set():
        x = (x * x + 7) % 1000003  # pure arithmetic: no syscalls, no sleeps


def _reactor_loop() -> None:
    """Turn the declared faults into real resource pressure."""
    stops: list = []
    while True:
        try:
            state = get_all()

            want = int(state.get("cpu_burn") or 0)
            while len(stops) < want:
                ev = threading.Event()
                threading.Thread(target=_burn_cpu, args=(ev,), daemon=True).start()
                stops.append(ev)
            while len(stops) > want:
                stops.pop().set()

            leak = int(state.get("mem_leak_mb") or 0)
            if leak:
                with _lock:
                    for _ in range(leak):
                        # bytearray is real, non-shareable RSS -- not just a ref
                        _leaked.append(bytearray(1024 * 1024))
            elif _leaked:
                with _lock:
                    _leaked.clear()

            fill = int(state.get("disk_fill_mb") or 0)
            if fill:
                os.makedirs("/data", exist_ok=True)
                with open("/data/chaos_fill.bin", "ab") as fh:
                    for _ in range(fill):
                        fh.write(b"\0" * 1024 * 1024)
                set_fault("disk_fill_mb", 0)  # one-shot, so it does not run away
        except Exception:
            pass
        time.sleep(60 if (get("mem_leak_mb") or 0) else 5)


def _refresh_loop() -> None:
    """Keep the fault cache warm. Cheap, so it can run often."""
    while True:
        try:
            refresh()
        except Exception:
            pass
        time.sleep(REFRESH_SECONDS)


def start_background() -> None:
    # Two loops on purpose. Reading the fault flags is cheap and wants to be
    # frequent; allocating leaked memory and spawning CPU burners is expensive
    # and wants to be rare. One loop would force the same interval on both.
    refresh()  # populate the cache before the first request arrives
    threading.Thread(target=_refresh_loop, daemon=True).start()
    threading.Thread(target=_reactor_loop, daemon=True).start()
