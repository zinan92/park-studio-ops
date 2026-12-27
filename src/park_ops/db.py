"""Park Studio OPS SQLite 存储（~/.park-ops/ops.db）。"""
from __future__ import annotations

import functools
import sqlite3
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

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


# 后加的列：(表, 列, 定义)。只追加，不改动已有列。
_ADDED_COLUMNS = (
    ("comment_leads", "draft_edited", "INTEGER NOT NULL DEFAULT 0"),
    ("dm_messages", "draft_edited", "INTEGER NOT NULL DEFAULT 0"),
    ("clients", "uid", "TEXT"),
    ("clients", "studio_client_id", "INTEGER"),
    ("clients", "platform", "TEXT NOT NULL DEFAULT ''"),
    ("clients", "work_id", "TEXT NOT NULL DEFAULT ''"),
    ("clients", "work_title", "TEXT NOT NULL DEFAULT ''"),
    ("clients", "comment_id", "TEXT NOT NULL DEFAULT ''"),
    ("clients", "received_cents", "INTEGER NOT NULL DEFAULT 0"),
    ("clients", "consultations", "INTEGER NOT NULL DEFAULT 0"),
    ("ops_intake_leads", "work_id", "TEXT NOT NULL DEFAULT ''"),
    ("ops_intake_leads", "work_title", "TEXT NOT NULL DEFAULT ''"),
)


def atomic(fn: Callable[..., Any]) -> Callable[..., Any]:
    """写操作要么全部生效、要么全部撤销。出错不回滚的话，该线程的连接会一直占着写锁。"""

    @functools.wraps(fn)
    def wrapper(conn: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            result = fn(conn, *args, **kwargs)
            conn.commit()
            return result
        except BaseException:
            conn.rollback()
            raise

    return wrapper


class NotFound(LookupError):
    """要处理的记录不存在。"""


def new_uid() -> str:
    """线索的固定编号，与 Park Studio 对应客户时使用。"""
    return f"ops-{uuid.uuid4().hex}"


def _open(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), check_same_thread=False, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000")
    return conn


def _init(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA_SQL)
    for table, col, ddl in _ADDED_COLUMNS:
        if col not in {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
    for (cid,) in conn.execute("SELECT id FROM clients WHERE uid IS NULL").fetchall():
        conn.execute("UPDATE clients SET uid=? WHERE id=?", (new_uid(), cid))
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS clients_uid ON clients(uid)")
    conn.commit()


def connect(path: Path | None = None) -> sqlite3.Connection:
    """单线程使用的连接（命令行、测试）。"""
    target = Path(path) if path else db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = _open(target)
    _init(conn)
    return conn


class ThreadLocalConnection:
    """每个线程一条连接。

    FastAPI 会在多个线程里处理请求。共用一条连接时，一个请求的 commit 会提交另一个请求写到一半的内容，
    并偶发 InterfaceError。各用各的连接后，事务互不干扰，写入排队由 SQLite 处理。
    """

    def __init__(self, path: Path | None = None) -> None:
        self._path = Path(path) if path else db_path()
        self._local = threading.local()
        connect(self._path).close()

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._local.conn = _open(self._path)
        return conn

    def __getattr__(self, name: str) -> Any:
        return getattr(self._conn(), name)

    def __enter__(self) -> sqlite3.Connection:
        return self._conn().__enter__()

    def __exit__(self, *exc: Any) -> Any:
        return self._conn().__exit__(*exc)


def log_event(conn: sqlite3.Connection, platform: str, action: str, result: str = "") -> None:
    conn.execute(
        "INSERT INTO ops_logs(ts, platform, action, result) VALUES (?,?,?,?)",
        (now_iso(), (platform or "")[:32], (action or "")[:80], (result or "")[:200]),
    )
