"""从评论、私信或问卷转来的客户线索。每条都有固定 uid，用来与 Park Studio 对应。"""
from __future__ import annotations

import sqlite3
from typing import Any

from . import db

_FIELDS = (
    "name", "niche", "stage", "amount", "source", "next_step", "note",
    "platform", "work_id", "work_title", "comment_id",
)


def create(conn: sqlite3.Connection, **values: Any) -> int:
    unknown = set(values) - set(_FIELDS)
    if unknown:
        raise TypeError(f"未知字段：{unknown}")
    row = {"uid": db.new_uid(), "created_at": db.now_iso(), **values}
    cur = conn.execute(
        f"INSERT INTO clients({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values())
    )
    return int(cur.lastrowid)


def update(conn: sqlite3.Connection, client_id: int, **values: Any) -> None:
    unknown = set(values) - set(_FIELDS)
    if unknown:
        raise TypeError(f"未知字段：{unknown}")
    conn.execute(f"UPDATE clients SET {', '.join(f'{k}=?' for k in values)} WHERE id=?", (*values.values(), client_id))


def recent(conn: sqlite3.Connection, limit: int = 100) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute("SELECT * FROM clients ORDER BY id DESC LIMIT ?", (limit,))]
