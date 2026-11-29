"""search -- the CPU-bound service.

Every other service in the lab waits on I/O. This one actually burns CPU, so
it is the one that teaches the difference between "slow because it is waiting"
and "slow because it is computing". Under load you will see process CPU climb,
latency climb with it, and the database stay completely idle.
"""
import os
import threading
import time
import unicodedata

from obslib import create_app, db, logstruct, metrics

SERVICE = "search"
INDEX_REFRESH_SECONDS = int(os.getenv("INDEX_REFRESH_SECONDS", "600"))
log = logstruct.setup_logging()

_index: dict = {}
_index_built_at: float | None = None


def _normalise(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c)
    )


def _build_index() -> None:
    """Load products into an in-memory inverted index."""
    global _index_built_at
    started = time.perf_counter()
    rows = db.query(
        "SELECT sku, name, warehouse FROM inventory", operation="load_index"
    )
    index: dict = {}
    for row in rows:
        for token in _normalise(f"{row['sku']} {row['name']} {row['warehouse']}").split():
            index.setdefault(token, []).append(row["sku"])
    _index.clear()
    _index.update(index)
    _index_built_at = time.time()
    duration = time.perf_counter() - started
    metrics.JOB_RUNS.labels(SERVICE, "build_index", "success").inc()
    metrics.JOB_DURATION.labels(SERVICE, "build_index").observe(duration)
    metrics.JOB_LAST_SUCCESS.labels(SERVICE, "build_index").set(time.time())
    metrics.QUEUE_DEPTH.labels(SERVICE, "index_terms").set(len(_index))
    logstruct.log(
        log, "info", "index built", terms=len(_index), documents=len(rows),
        duration_s=round(duration, 3),
    )


def _index_keeper() -> None:
    """Build the index, retrying until the database is actually there.

    A one-shot build in the startup hook looks fine and then bites you: on a
    cold `compose up` Postgres is still running its init scripts, the build
    fails once, and the service stays permanently not-ready with no errors in
    sight. Readiness is honest about it, but nothing ever retries.

    So: keep trying on a short backoff until the first build succeeds, then
    refresh on a long interval. Startup must tolerate a dependency that is not
    up yet -- in Kubernetes this is the difference between a pod that goes
    ready late and a pod that never goes ready at all.
    """
    backoff = 2
    while not _index:
        try:
            _build_index()
        except Exception as exc:
            logstruct.log(
                log, "warning", "index build failed, will retry",
                error=str(exc).strip().splitlines()[0], retry_in_s=backoff,
            )
            time.sleep(backoff)
            backoff = min(backoff * 2, 30)
    while True:
        time.sleep(INDEX_REFRESH_SECONDS)
        try:
            _build_index()
        except Exception as exc:
            metrics.JOB_RUNS.labels(SERVICE, "build_index", "failure").inc()
            logstruct.log(log, "error", "index refresh failed", error=str(exc).strip())


app = create_app(
    ready_check=lambda: {"postgres": db.ping(), "index": bool(_index)},
    on_startup=lambda: threading.Thread(target=_index_keeper, daemon=True).start(),
)


@app.get("/search")
def search(q: str, fuzzy: bool = False, limit: int = 20):
    tokens = _normalise(q).split()
    if not tokens:
        return {"query": q, "results": []}

    if fuzzy:
        # O(terms x tokens) edit-distance scan: no index, pure CPU.
        # This is the knob that makes `top` interesting.
        hits: dict = {}
        for term, skus in _index.items():
            for token in tokens:
                if _levenshtein(term, token) <= 2:
                    for sku in skus:
                        hits[sku] = hits.get(sku, 0) + 1
    else:
        hits = {}
        for token in tokens:
            for sku in _index.get(token, []):
                hits[sku] = hits.get(sku, 0) + 1

    ranked = sorted(hits.items(), key=lambda kv: -kv[1])[: min(limit, 100)]
    return {
        "query": q,
        "fuzzy": fuzzy,
        "matched": len(hits),
        "results": [{"sku": sku, "score": score} for sku, score in ranked],
    }


def _levenshtein(a: str, b: str) -> int:
    if abs(len(a) - len(b)) > 2:
        return 99
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


@app.post("/search/reindex")
def reindex():
    _build_index()
    return {"terms": len(_index), "built_at": _index_built_at}


@app.get("/search/index")
def index_info():
    return {
        "terms": len(_index),
        "built_at": _index_built_at,
        "age_seconds": round(time.time() - _index_built_at, 1) if _index_built_at else None,
    }
