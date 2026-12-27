"""从 Park Studio 的 studio.db 导入拆分前的运营数据。可以重复运行，不会产生重复记录。"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

from . import db

_PLATFORMS = "platform IN ('xhs','douyin','channels','x')"
_DONE_KEY = "migrated_from_park_studio"
_REPAIRED_KEY = "client_ids_v2"
_CLIENT_COLS = ("name", "niche", "stage", "amount", "source", "next_step", "note", "created_at")
_KEYS = {
    "comment_leads": ("platform", "work_id", "comment_id"),
    "dm_messages": ("platform", "thread_id", "message_id"),
    "ops_intake_leads": ("id",),
}
_COPIES = (  # (表, 筛选)
    ("platform_status", _PLATFORMS),
    ("platform_sync_state", f"kind='ops' AND {_PLATFORMS}"),
    ("ops_groups", ""),
    ("ops_group_snapshots", ""),
    ("comment_leads", _PLATFORMS),
    ("dm_messages", _PLATFORMS),
    ("ops_intake_leads", ""),
)


def studio_dir() -> Path:
    return Path(os.environ.get("PARK_STUDIO_DATA") or "~/.park-studio").expanduser()


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def _flag(conn: sqlite3.Connection, key: str) -> bool:
    return conn.execute("SELECT 1 FROM kv WHERE k=?", (key,)).fetchone() is not None


def _set_flag(conn: sqlite3.Connection, key: str) -> None:
    conn.execute("INSERT OR REPLACE INTO kv(k, v) VALUES (?, ?)", (key, db.now_iso()))


def _referenced(conn: sqlite3.Connection, client_id: int) -> bool:
    return any(conn.execute(f"SELECT 1 FROM {t} WHERE client_id=? LIMIT 1", (client_id,)).fetchone() for t in _KEYS)


def _map_clients(src: sqlite3.Connection, conn: sqlite3.Connection) -> tuple[dict[int, int], int, list[int]]:
    """返回 {Park Studio 客户编号: OPS 客户编号}、新增数、多余副本的编号。

    早期版本导入客户时没有保留编号，重复导入还会多出一份。这里认领已有的副本，挑出多余且没动过的。
    """
    mapping: dict[int, int] = {}
    added = 0
    spares: list[int] = []
    cols = [c for c in _CLIENT_COLS if c in _columns(src, "clients")]
    for s in src.execute(f"SELECT id, {', '.join(cols)} FROM clients ORDER BY id").fetchall():
        known = conn.execute("SELECT id FROM clients WHERE studio_client_id=?", (s["id"],)).fetchone()
        if known:
            mapping[s["id"]] = known["id"]
            continue
        copies = conn.execute(
            "SELECT * FROM clients WHERE studio_client_id IS NULL AND name=? AND created_at=? ORDER BY id",
            (s["name"], s["created_at"]),
        ).fetchall()
        if not copies:
            cur = conn.execute(
                f"INSERT INTO clients(uid, studio_client_id, {', '.join(cols)}) VALUES (?, ?, {', '.join('?' * len(cols))})",
                (db.new_uid(), s["id"], *(s[c] for c in cols)),
            )
            mapping[s["id"]] = int(cur.lastrowid)
            added += 1
            continue
        untouched = [c for c in copies if all(c[k] == s[k] for k in cols) and not c["comment_id"]]
        # 优先认领改过的那份，保留使用者的修改
        keep = next((c for c in copies if c not in untouched), copies[0])
        mapping[s["id"]] = keep["id"]
        conn.execute("UPDATE clients SET studio_client_id=? WHERE id=?", (s["id"], keep["id"]))
        twins = src.execute(
            "SELECT COUNT(*) FROM clients WHERE name=? AND created_at=? AND id>?", (s["name"], s["created_at"], s["id"])
        ).fetchone()[0]
        spares += [c["id"] for c in untouched if c["id"] != keep["id"]][twins:]
    return mapping, added, spares


def _repair_links(src: sqlite3.Connection, conn: sqlite3.Connection, tables: set[str], mapping: dict[int, int]) -> int:
    """早期导入的评论仍写着 Park Studio 的客户编号，改成 OPS 自己的。只处理与来源完全一致的旧值，只跑一次。"""
    fixed = 0
    for table, keys in _KEYS.items():
        if table not in tables:
            continue
        where = " AND ".join(f"{k}=?" for k in keys)
        for s in src.execute(f"SELECT {', '.join(keys)}, client_id FROM {table} WHERE client_id IS NOT NULL").fetchall():
            cur = conn.execute(
                f"UPDATE {table} SET client_id=? WHERE {where} AND client_id=?",
                (mapping.get(s["client_id"]), *(s[k] for k in keys), s["client_id"]),
            )
            fixed += cur.rowcount
    return fixed


def _copy(src: sqlite3.Connection, conn: sqlite3.Connection, table: str, where: str, mapping: dict[int, int]) -> int:
    dst = set(_columns(conn, table))
    cols = [c for c in _columns(src, table) if c in dst]
    sql = f"INSERT OR IGNORE INTO {table}({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
    n = 0
    for r in src.execute(f"SELECT {', '.join(cols)} FROM {table}" + (f" WHERE {where}" if where else "")).fetchall():
        values = [mapping.get(r[c]) if c == "client_id" else r[c] for c in cols]
        n += conn.execute(sql, values).rowcount
    return n


def _copy_broadcasts(src: sqlite3.Connection, conn: sqlite3.Connection) -> int:
    cols = ("group_id", "kind", "day", "title", "content", "sent_at")
    n = 0
    for r in src.execute(f"SELECT {', '.join(cols)} FROM ops_group_broadcasts").fetchall():
        n += conn.execute(
            f"""INSERT INTO ops_group_broadcasts({', '.join(cols)}) SELECT ?,?,?,?,?,?
                WHERE NOT EXISTS (SELECT 1 FROM ops_group_broadcasts WHERE group_id=? AND kind=? AND sent_at=?)""",
            (*tuple(r), r["group_id"], r["kind"], r["sent_at"]),
        ).rowcount
    return n


def _fill_origins(conn: sqlite3.Connection) -> None:
    """给由评论转来的客户补上来源作品，供归因使用。"""
    conn.execute(
        """UPDATE clients SET (platform, work_id, work_title, comment_id) =
             (SELECT platform, work_id, work_title, comment_id FROM comment_leads l WHERE l.client_id=clients.id LIMIT 1)
           WHERE comment_id='' AND EXISTS (SELECT 1 FROM comment_leads l WHERE l.client_id=clients.id)"""
    )


def _backup(conn: sqlite3.Connection) -> str:
    """改动已有数据前先留一份。"""
    main = next(r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main")
    target = Path(f"{main}.before-client-fix")
    if not target.exists():
        with sqlite3.connect(str(target)) as copy:
            conn.backup(copy)
        copy.close()
        os.chmod(target, 0o600)
    return str(target)


def run(conn: sqlite3.Connection, studio_db: Path | None = None, *, auto: bool = False) -> dict[str, Any]:
    """auto=True 用于启动时：全新数据库做完整导入；早期版本导入过的只修正客户编号；其余跳过。"""
    path = Path(studio_db).expanduser() if studio_db else studio_dir() / "studio.db"
    if not path.is_file():
        return {"ok": False, "migrated": False, "reason": f"未找到 {path}"}
    had_import, repaired = _flag(conn, _DONE_KEY), _flag(conn, _REPAIRED_KEY)
    if auto and had_import and repaired:
        return {"ok": True, "migrated": False, "reason": "已完成过迁移"}
    if auto and not had_import and any(conn.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone() for t in _KEYS):
        return {"ok": True, "migrated": False, "reason": "当前数据库已有数据"}

    backup = _backup(conn) if had_import and not repaired else ""
    src = sqlite3.connect(str(path))
    src.row_factory = sqlite3.Row
    counts: dict[str, int] = {}
    try:
        tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        with conn:
            mapping: dict[int, int] = {}
            spares: list[int] = []
            if "clients" in tables:
                mapping, counts["clients"], spares = _map_clients(src, conn)
            if had_import and not repaired:
                counts["linksRepaired"] = _repair_links(src, conn, tables, mapping)
            unused = [i for i in spares if not _referenced(conn, i)]
            conn.executemany("DELETE FROM clients WHERE id=?", [(i,) for i in unused])
            counts["duplicatesRemoved"] = len(unused)
            if not (auto and had_import):
                for table, where in _COPIES:
                    if table in tables:
                        counts[table] = _copy(src, conn, table, where, mapping)
                if "ops_group_broadcasts" in tables:
                    counts["ops_group_broadcasts"] = _copy_broadcasts(src, conn)
                if "kv" in tables:
                    for r in src.execute("SELECT k, v FROM kv WHERE k IN ('ops_hub_last_sync','ops_intake_last_sync')"):
                        conn.execute("INSERT OR IGNORE INTO kv(k, v) VALUES (?,?)", tuple(r))
            _fill_origins(conn)
            _set_flag(conn, _DONE_KEY)
            _set_flag(conn, _REPAIRED_KEY)
            detail = " · ".join(f"{k} {v}" for k, v in counts.items() if v) or "没有新数据"
            db.log_event(conn, "迁移", "从 Park Studio 导入", detail)
    finally:
        src.close()
    return {"ok": True, "migrated": True, "counts": counts, "backup": backup}
