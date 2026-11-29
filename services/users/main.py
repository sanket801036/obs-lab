"""users -- the simplest service. Baseline for 'what healthy looks like'."""
from fastapi import HTTPException

from obslib import create_app, db

app = create_app(ready_check=lambda: {"postgres": db.ping()})


@app.get("/users")
def list_users(page: int = 1, limit: int = 50):
    limit = min(limit, 200)
    rows = db.query(
        "SELECT id, email, full_name, status, created_at FROM users "
        "ORDER BY id LIMIT %s OFFSET %s",
        (limit, (page - 1) * limit),
        operation="list_users",
    )
    total = db.query("SELECT count(*) AS c FROM users", operation="count_users")[0]["c"]
    return {"page": page, "limit": limit, "total": total, "items": rows}


@app.get("/users/{user_id}")
def get_user(user_id: int):
    rows = db.query(
        "SELECT id, email, full_name, status, created_at FROM users WHERE id = %s",
        (user_id,),
        operation="get_user",
    )
    if not rows:
        raise HTTPException(404, "user not found")
    return rows[0]
