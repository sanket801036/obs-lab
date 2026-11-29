"""auth -- token issue/verify. Sessions in Redis, users in Postgres.

Readiness checks *both* dependencies, so a Redis outage shows up as
app_ready == 0 for auth while the other services stay ready. That asymmetry is
a good interview talking point: liveness vs readiness.
"""
import os
import time
import uuid

import redis
from fastapi import HTTPException
from pydantic import BaseModel

from obslib import create_app, db, metrics

SERVICE = "auth"
TOKEN_TTL = int(os.getenv("TOKEN_TTL_SECONDS", "3600"))
rds = redis.Redis.from_url(
    os.getenv("REDIS_URL", "redis://redis:6379/0"), decode_responses=True,
    socket_connect_timeout=2, socket_timeout=2,
)


def _redis_ok() -> bool:
    try:
        return bool(rds.ping())
    except Exception:
        metrics.DEP_ERRORS.labels(SERVICE, "redis", "ping").inc()
        return False


app = create_app(ready_check=lambda: {"postgres": db.ping(), "redis": _redis_ok()})


class LoginRequest(BaseModel):
    email: str
    password: str = "demo"


@app.post("/auth/login")
def login(body: LoginRequest):
    started = time.perf_counter()
    rows = db.query(
        "SELECT id, email, status FROM users WHERE email = %s", (body.email,),
        operation="find_user",
    )
    if not rows:
        raise HTTPException(401, "invalid credentials")
    if rows[0]["status"] != "active":
        raise HTTPException(403, "account disabled")

    token = uuid.uuid4().hex
    try:
        rds.setex(f"session:{token}", TOKEN_TTL, str(rows[0]["id"]))
    except Exception:
        metrics.DEP_ERRORS.labels(SERVICE, "redis", "setex").inc()
        raise HTTPException(503, "session store unavailable")
    metrics.DEP_LATENCY.labels(SERVICE, "redis", "setex").observe(
        time.perf_counter() - started
    )
    return {"token": token, "expires_in": TOKEN_TTL, "user_id": rows[0]["id"]}


@app.get("/auth/verify")
def verify(token: str):
    try:
        user_id = rds.get(f"session:{token}")
    except Exception:
        metrics.DEP_ERRORS.labels(SERVICE, "redis", "get").inc()
        raise HTTPException(503, "session store unavailable")
    if not user_id:
        raise HTTPException(401, "token expired or unknown")
    return {"valid": True, "user_id": int(user_id)}


@app.get("/auth/sessions")
def session_count():
    try:
        count = len(list(rds.scan_iter("session:*", count=500)))
    except Exception:
        raise HTTPException(503, "session store unavailable")
    metrics.QUEUE_DEPTH.labels(SERVICE, "active_sessions").set(count)
    return {"active_sessions": count}
