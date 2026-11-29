#!/usr/bin/env python3
"""Traffic generator.

Dashboards are unreadable with no traffic: every rate() is zero and every
percentile is empty, so you cannot tell "healthy" from "not running". This
produces a steady, realistic mix so the baseline on each panel is a real
baseline -- which is the only way a deviation means anything.

    python scripts/python/loadgen.py                  # steady, 5 req/s, forever
    python scripts/python/loadgen.py --rps 20         # busier
    python scripts/python/loadgen.py --duration 300   # five minutes then stop
    python scripts/python/loadgen.py --profile heavy   # include expensive calls

Run it in its own terminal and leave it there while you work through a
scenario. Press Ctrl-C to stop.
"""
import argparse
import json
import random
import signal
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter

BASE = "http://localhost:8001"
_stop = threading.Event()

# (method, path, weight). Weights model a read-heavy application: list screens
# and lookups dominate, writes are rare, expensive aggregates rarer still.
LIGHT = [
    ("GET", "/api/orders?page={page}&limit=20", 30),
    ("GET", "/api/inventory/SKU-{sku:06d}", 20),
    ("GET", "/api/search?q={term}", 15),
    ("GET", "/api/status", 5),
]
HEAVY = LIGHT + [
    ("GET", "/api/dashboard", 10),
    ("GET", "/api/search?q={term}&fuzzy=true", 4),
]
TERMS = ["steel", "copper bracket", "gasket", "brass", "nylon washer",
         "carbon filter", "ceramic", "alloy bolt", "mk ii", "compact"]

stats = Counter()
_lock = threading.Lock()


def build_url(spec: str) -> str:
    return BASE + spec.format(
        page=random.randint(1, 50),
        sku=random.randint(1, 3000),
        term=random.choice(TERMS).replace(" ", "+"),
    )


def fire(spec: tuple, timeout: float) -> None:
    method, path, _ = spec
    url = build_url(path)
    started = time.perf_counter()
    try:
        req = urllib.request.Request(url, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            code = resp.status
            size = len(resp.read())
    except urllib.error.HTTPError as exc:
        code, size = exc.code, 0
    except Exception as exc:
        code, size = type(exc).__name__, 0
    elapsed = time.perf_counter() - started
    with _lock:
        stats[code] += 1
        stats["_requests"] += 1
        stats["_bytes"] += size
        stats["_seconds"] += elapsed


def worker(mix: list, rps_per_worker: float, timeout: float) -> None:
    weights = [w for _, _, w in mix]
    gap = 1.0 / rps_per_worker if rps_per_worker > 0 else 0.2
    while not _stop.is_set():
        fire(random.choices(mix, weights=weights, k=1)[0], timeout)
        # jitter, so requests are not a drum beat that aliases with the
        # 15s scrape interval and produces a sawtooth graph
        _stop.wait(gap * random.uniform(0.5, 1.5))


def report(interval: int) -> None:
    last = Counter()
    while not _stop.is_set():
        _stop.wait(interval)
        with _lock:
            now = stats.copy()
        n = now["_requests"] - last["_requests"]
        secs = now["_seconds"] - last["_seconds"]
        byts = now["_bytes"] - last["_bytes"]
        codes = {k: now[k] - last[k] for k in now if not str(k).startswith("_")}
        codes = {k: v for k, v in codes.items() if v}
        if n:
            print(f"[{time.strftime('%H:%M:%S')}] {n / interval:5.1f} req/s  "
                  f"avg {secs / n * 1000:6.1f} ms  "
                  f"{byts / max(n, 1) / 1024:7.1f} KB/req  {codes}")
        last = now


def main() -> int:
    global BASE
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default=BASE, help="gateway base URL")
    ap.add_argument("--rps", type=float, default=5.0, help="target requests per second")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--duration", type=int, default=0, help="seconds; 0 means run forever")
    ap.add_argument("--timeout", type=float, default=15.0)
    ap.add_argument("--profile", choices=["light", "heavy"], default="light",
                    help="heavy adds the fan-out dashboard call and fuzzy search")
    ap.add_argument("--report-interval", type=int, default=10)
    args = ap.parse_args()

    BASE = args.base.rstrip("/")
    mix = LIGHT if args.profile == "light" else HEAVY

    signal.signal(signal.SIGINT, lambda *_: _stop.set())
    print(f"load: {args.rps} req/s across {args.workers} workers, profile={args.profile}, "
          f"target={BASE}\nCtrl-C to stop\n")

    threading.Thread(target=report, args=(args.report_interval,), daemon=True).start()
    threads = [
        threading.Thread(target=worker, args=(mix, args.rps / args.workers, args.timeout),
                         daemon=True)
        for _ in range(args.workers)
    ]
    for t in threads:
        t.start()

    deadline = time.time() + args.duration if args.duration else None
    try:
        while not _stop.is_set():
            if deadline and time.time() >= deadline:
                _stop.set()
            time.sleep(0.5)
    except KeyboardInterrupt:
        _stop.set()

    total = stats["_requests"]
    print(f"\nstopped after {total} requests")
    if total:
        print(json.dumps({str(k): v for k, v in sorted(stats.items(), key=lambda kv: str(kv[0]))},
                         indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
