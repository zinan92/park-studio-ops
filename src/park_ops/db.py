"""Park Studio OPS SQLite 存储（~/.park-ops/ops.db）与从 ~/.park-studio/studio.db 无损导入。"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from . import config

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS kv (
    k TEXT PRIMARY KEY,
    v TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS platform_status (
    platform TEXT PRIMARY KEY,
    state TEXT NOT NULL DEFAULT 'unconnected',
    detail TEXT NOT NULL DEFAULT '未检查',
    checked_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS platform_sync_state (
    platform TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'ops',
    status TEXT NOT NULL DEFAULT 'never',
    count INTEGER NOT NULL DEFAULT 0,
    error_msg TEXT NOT NULL DEFAULT '',
    last_attempt_at TEXT NOT NULL DEFAULT '',
    last_success_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (platform, kind)
);

CREATE TABLE IF NOT EXISTS comment_leads (
    platform TEXT NOT NULL,
    work_id TEXT NOT NULL,
    comment_id TEXT NOT NULL,
    work_title TEXT NOT NULL DEFAULT '',
    author_name TEXT NOT NULL DEFAULT '',
    author_bio TEXT NOT NULL DEFAULT '',
    ip_label TEXT NOT NULL DEFAULT '',
    lead_tier TEXT NOT NULL DEFAULT 'C',
    text TEXT NOT NULL DEFAULT '',
    digg_count INTEGER NOT NULL DEFAULT 0,
    reply_count INTEGER NOT NULL DEFAULT 0,
    comment_ts INTEGER NOT NULL DEFAULT 0,
    intent TEXT NOT NULL DEFAULT 'general',
    intent_tag TEXT NOT NULL DEFAULT '泛互动',
    intent_score INTEGER NOT NULL DEFAULT 20,
    status TEXT NOT NULL DEFAULT 'pending',
    draft_reply TEXT NOT NULL DEFAULT '',
    template_key TEXT NOT NULL DEFAULT 'dm_guide',
    replied_text TEXT NOT NULL DEFAULT '',
    replied_at TEXT DEFAULT NULL,
    client_id INTEGER DEFAULT NULL,
    collected_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (platform, work_id, comment_id)
);

CREATE TABLE IF NOT EXISTS dm_messages (
    platform TEXT NOT NULL,
    thread_id TEXT NOT NULL,
    message_id TEXT NOT NULL,
    sender_name TEXT NOT NULL DEFAULT '',
    sender_handle TEXT NOT NULL DEFAULT '',
    sender_bio TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL DEFAULT '',
    context_summary TEXT NOT NULL DEFAULT '',
    msg_ts INTEGER NOT NULL DEFAULT 0,
    needs_reply INTEGER NOT NULL DEFAULT 1,
    priority_tier TEXT NOT NULL DEFAULT 'A',
    priority_reason TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    draft_reply TEXT NOT NULL DEFAULT '',
    template_key TEXT NOT NULL DEFAULT 'dm_guide',
    replied_text TEXT NOT NULL DEFAULT '',
    replied_at TEXT DEFAULT NULL,
    client_id INTEGER DEFAULT NULL,
    url TEXT NOT NULL DEFAULT '',
    collected_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (platform, thread_id, message_id)
);

CREATE TABLE IF NOT EXISTS ops_groups (
    id TEXT PRIMARY KEY,
    platform TEXT NOT NULL,
    name TEXT NOT NULL,
    tier TEXT NOT NULL DEFAULT 'free_local',
    member_count INTEGER NOT NULL DEFAULT 0,
    entry_hint TEXT NOT NULL DEFAULT '',
    daily_enabled INTEGER NOT NULL DEFAULT 1,
    survey_interval_days INTEGER NOT NULL DEFAULT 3,
    last_daily_sent_at TEXT NOT NULL DEFAULT '',
    last_survey_sent_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ops_group_snapshots (
    group_id TEXT NOT NULL,
    day TEXT NOT NULL,
    member_count INTEGER NOT NULL DEFAULT 0,
    recorded_at TEXT NOT NULL,
    PRIMARY KEY (group_id, day)
);

CREATE TABLE IF NOT EXISTS ops_group_broadcasts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    day TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    sent_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ops_intake_leads (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL DEFAULT 'consultation_web',
    name TEXT NOT NULL DEFAULT '',
    wechat TEXT NOT NULL DEFAULT '',
    topics_json TEXT NOT NULL DEFAULT '[]',
    message TEXT NOT NULL DEFAULT '',
    budget_label TEXT NOT NULL DEFAULT '',
    service_mode TEXT NOT NULL DEFAULT 'demand',
    intent_tier TEXT NOT NULL DEFAULT 'free',
    stage TEXT NOT NULL DEFAULT 'new',
    amount INTEGER NOT NULL DEFAULT 0,
    platform TEXT NOT NULL DEFAULT '',
    client_id INTEGER DEFAULT NULL,
    submitted_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS clients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    niche TEXT DEFAULT '',
    stage TEXT NOT NULL DEFAULT '新线索',
    amount INTEGER NOT NULL DEFAULT 0,
    source TEXT DEFAULT '',
    next_step TEXT DEFAULT '',
    note TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ops_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    platform TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    result TEXT NOT NULL DEFAULT ''
);
"""


def now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def db_path() -> Path:
    return config.data_dir() / "ops.db"


def connect(path: Path | None = None) -> sqlite3.Connection:
    target = Path(path) if path else db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA_SQL)
    conn.commit()
    return conn


def log_event(conn: sqlite3.Connection, platform: str, action: str, result: str = "") -> None:
    conn.execute(
        "INSERT INTO ops_logs(ts, platform, action, result) VALUES (?,?,?,?)",
        (now_iso(), (platform or "")[:32], (action or "")[:80], (result or "")[:200]),
    )


def migrate_from_park_studio(
    conn: sqlite3.Connection,
    studio_db: Path | None = None,
    *,
    only_if_empty: bool = False,
) -> dict[str, Any]:
    """从旧 ~/.park-studio/studio.db 无损迁移历史评论、私信、平台状态、粉丝群与问卷数据。"""
    src_path = Path(studio_db).expanduser() if studio_db else Path("~/.park-studio/studio.db").expanduser()
    if not src_path.is_file():
        return {"ok": False, "migrated": False, "reason": "未找到 ~/.park-studio/studio.db"}

    if only_if_empty:
        done = conn.execute("SELECT v FROM kv WHERE k='migrated_from_park_studio'").fetchone()
        if done:
            return {"ok": True, "migrated": False, "reason": "已完成过迁移"}
        cm_n = conn.execute("SELECT COUNT(*) FROM comment_leads").fetchone()[0]
        dm_n = conn.execute("SELECT COUNT(*) FROM dm_messages").fetchone()[0]
        if cm_n > 0 or dm_n > 0:
            return {"ok": True, "migrated": False, "reason": "当前数据库已有数据"}

    src = sqlite3.connect(str(src_path))
    src.row_factory = sqlite3.Row
    counts: dict[str, int] = {}
    try:
        src_tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}

        def copy_table(table: str, cols: list[str], where: str = "") -> int:
            if table not in src_tables:
                return 0
            actual_cols = {r[1] for r in src.execute(f"PRAGMA table_info({table})").fetchall()}
            use_cols = [c for c in cols if c in actual_cols]
            if not use_cols:
                return 0
            q = f"SELECT {', '.join(use_cols)} FROM {table}" + (f" WHERE {where}" if where else "")
            rows = src.execute(q).fetchall()
            if not rows:
                return 0
            placeholders = ", ".join(["?"] * len(use_cols))
            ins = f"INSERT OR IGNORE INTO {table}({', '.join(use_cols)}) VALUES ({placeholders})"
            n = 0
            for r in rows:
                cur = conn.execute(ins, tuple(r[c] for c in use_cols))
                if cur.rowcount > 0:
                    n += 1
            return n

        counts["platform_status"] = copy_table(
            "platform_status",
            ["platform", "state", "detail", "checked_at", "updated_at"],
            "platform IN ('xhs','douyin','channels','x')",
        )
        counts["platform_sync_state"] = copy_table(
            "platform_sync_state",
            ["platform", "kind", "status", "count", "error_msg", "last_attempt_at", "last_success_at"],
            "kind='ops' AND platform IN ('xhs','douyin','channels','x')",
        )
        counts["comment_leads"] = copy_table(
            "comment_leads",
            [
                "platform", "work_id", "comment_id", "work_title", "author_name", "author_bio",
                "ip_label", "lead_tier", "text", "digg_count", "reply_count", "comment_ts",
                "intent", "intent_tag", "intent_score", "status", "draft_reply", "template_key",
                "replied_text", "replied_at", "client_id", "collected_at", "updated_at",
            ],
            "platform IN ('xhs','douyin','channels','x')",
        )
        counts["dm_messages"] = copy_table(
            "dm_messages",
            [
                "platform", "thread_id", "message_id", "sender_name", "sender_handle", "sender_bio",
                "text", "context_summary", "msg_ts", "needs_reply", "priority_tier", "priority_reason",
                "status", "draft_reply", "template_key", "replied_text", "replied_at", "client_id",
                "url", "collected_at", "updated_at",
            ],
            "platform IN ('xhs','douyin','channels','x')",
        )
        counts["ops_groups"] = copy_table(
            "ops_groups",
            [
                "id", "platform", "name", "tier", "member_count", "entry_hint",
                "daily_enabled", "survey_interval_days", "last_daily_sent_at",
                "last_survey_sent_at", "created_at", "updated_at",
            ],
        )
        counts["ops_group_snapshots"] = copy_table(
            "ops_group_snapshots",
            ["group_id", "day", "member_count", "recorded_at"],
        )
        counts["ops_group_broadcasts"] = copy_table(
            "ops_group_broadcasts",
            ["group_id", "kind", "day", "title", "content", "sent_at"],
        )
        counts["ops_intake_leads"] = copy_table(
            "ops_intake_leads",
            [
                "id", "source", "name", "wechat", "topics_json", "message", "budget_label",
                "service_mode", "intent_tier", "stage", "amount", "platform", "client_id",
                "submitted_at", "updated_at",
            ],
        )
        counts["clients"] = copy_table(
            "clients",
            ["name", "niche", "stage", "amount", "source", "next_step", "note", "created_at"],
        )
        if "kv" in src_tables:
            for k in ("ops_hub_last_sync", "ops_intake_last_sync"):
                row = src.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
                if row:
                    conn.execute("INSERT OR IGNORE INTO kv(k, v) VALUES (?,?)", (k, str(row["v"])))

        conn.execute("INSERT OR REPLACE INTO kv(k, v) VALUES ('migrated_from_park_studio', ?)", (now_iso(),))
        log_event(
            conn,
            "迁移",
            "从 Park Studio 导入历史数据",
            f"评论 {counts.get('comment_leads', 0)} · 私信 {counts.get('dm_messages', 0)} · 群 {counts.get('ops_groups', 0)}",
        )
        conn.commit()
    finally:
        src.close()

    return {"ok": True, "migrated": True, "counts": counts}
