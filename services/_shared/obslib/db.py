"""Postgres access with a measured connection pool.

Two things here exist on purpose for the lab:
  * every query is timed into dependency_request_duration_seconds, so a slow
    query is visible in Grafana without touching the application code;
  * the pool is deliberately small (default 5). That is how you reproduce
    "the app is slow but CPU is idle" -- requests queue on the pool, not CPU.
"""
import contextlib
import os
import time

import psycopg2
from psycopg2 import pool as pgpool

from . import chaos, metrics

SERVICE = os.getenv("SERVICE_NAME", "unknown")
DSN = os.getenv(
    "DATABASE_URL", "postgresql://obs:obs@postgres:5432/obslab"
)
POOL_MIN = int(os.getenv("DB_POOL_MIN", "1"))
POOL_MAX = int(os.getenv("DB_POOL_MAX", "5"))

_pool: pgpool.ThreadedConnectionPool | None = None
_in_use = 0
_hogged: list = []


def init_pool() -> None:
    global _pool
    if _pool is None:
        _pool = pgpool.ThreadedConnectionPool(POOL_MIN, POOL_MAX, dsn=DSN)
        metrics.DB_POOL_MAX.labels(SERVICE).set(POOL_MAX)
        metrics.DB_POOL_IN_USE.labels(SERVICE).set(0)


@contextlib.contextmanager
def connection():
    global _in_use
    init_pool()
    conn = _pool.getconn()
    _in_use += 1
    metrics.DB_POOL_IN_USE.labels(SERVICE).set(_in_use)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        _in_use -= 1
        metrics.DB_POOL_IN_USE.labels(SERVICE).set(_in_use)
        _pool.putconn(conn)


def query(sql: str, params=None, operation: str = "query", fetch: bool = True):
    """Run SQL, timed and labelled. Honours the db_slow_ms fault."""
    slow_ms = int(chaos.get("db_slow_ms") or 0)
    started = time.perf_counter()
    try:
        with connection() as conn:
            with conn.cursor() as cur:
                if slow_ms:
                    # server-side sleep: shows up as DB time, not app time,
                    # exactly like a genuinely slow query would
                    cur.execute("SELECT pg_sleep(%s)", (slow_ms / 1000.0,))
                cur.execute(sql, params or ())
                if not fetch or cur.description is None:
                    return None
                cols = [d[0] for d in cur.description]
                return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception:
        metrics.DEP_ERRORS.labels(SERVICE, "postgres", operation).inc()
        raise
    finally:
        metrics.DEP_LATENCY.labels(SERVICE, "postgres", operation).observe(
            time.perf_counter() - started
        )


def apply_pool_hog() -> None:
    """Hold N connections open and idle, to starve the pool on demand."""
    global _hogged
    want = int(chaos.get("pool_hog") or 0)
    init_pool()
    while len(_hogged) < want:
        try:
            _hogged.append(_pool.getconn())
            metrics.DB_POOL_IN_USE.labels(SERVICE).set(_in_use + len(_hogged))
        except Exception:
            break
    while len(_hogged) > want:
        _pool.putconn(_hogged.pop())
        metrics.DB_POOL_IN_USE.labels(SERVICE).set(_in_use + len(_hogged))


def ping() -> bool:
    try:
        query("SELECT 1", operation="ping")
        return True
    except Exception:
        return False
