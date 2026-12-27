"""4 平台只读采集。每个平台一个模块，提供 scan(conn, cfg, result)。平台改版时只需改对应文件。"""
from __future__ import annotations

import sqlite3
from typing import Any

from .. import db
from ..catalog import PLATFORM_MAP, PLATFORMS
from ..cdp_tab import CaptchaBlocked, LoginExpired
from . import channels, douyin, x, xhs
from ._common import Scan

SCANNERS = {"xhs": xhs.scan, "douyin": douyin.scan, "channels": channels.scan, "x": x.scan}


class SyncRunning(RuntimeError):
    """已有一次同步在进行。"""


_running = False


@db.atomic
def _record(conn: sqlite3.Connection, r: Scan) -> None:
    name, now = PLATFORM_MAP[r.platform]["name"], db.now_iso()
    login = None
    if r.auth_expired:
        login = ("warn", f"{name}登录已失效，请点「打开登录页」重新扫码")
    elif r.ok:
        login = ("ok", f"已登录（最近同步：评论 {r.comments} · 私信 {r.dms}）")
    if login:
        conn.execute(
            """INSERT INTO platform_status(platform, state, detail, checked_at, updated_at) VALUES (?,?,?,?,?)
               ON CONFLICT(platform) DO UPDATE SET state=excluded.state, detail=excluded.detail,
                 checked_at=excluded.checked_at, updated_at=excluded.updated_at""",
            (r.platform, *login, now, now),
        )
    conn.execute(
        """INSERT INTO platform_sync_state(platform, kind, status, count, error_msg, last_attempt_at, last_success_at)
           VALUES (?, 'ops', ?, ?, ?, ?, ?)
           ON CONFLICT(platform, kind) DO UPDATE SET status=excluded.status, count=excluded.count,
             error_msg=excluded.error_msg, last_attempt_at=excluded.last_attempt_at,
             last_success_at=CASE WHEN excluded.status='ok' THEN excluded.last_success_at
                                  ELSE platform_sync_state.last_success_at END""",
        (r.platform, "ok" if r.ok else "warn", r.comments + r.dms, r.message, now, now if r.ok else ""),
    )
    if r.ok:
        conn.execute("INSERT OR REPLACE INTO kv(k, v) VALUES ('ops_hub_last_sync', ?)", (now,))
    tail = "" if r.ok else f" · 未完成：{r.message}"
    db.log_event(conn, name, "同步评论与私信", f"评论 {r.comments} · 私信 {r.dms}{tail}")


async def _scan_one(conn: sqlite3.Connection, pid: str, cfg: dict[str, Any]) -> dict[str, Any]:
    r = Scan(pid)
    try:
        await SCANNERS[pid](conn, cfg, r)
    except LoginExpired:
        r.auth_expired = True
    except CaptchaBlocked:
        r.captcha = True
    except Exception as exc:
        r.errors.append(str(exc) or type(exc).__name__)
    _record(conn, r)
    return {
        "ok": r.ok,
        "platform": pid,
        "name": PLATFORM_MAP[pid]["name"],
        "commentsScanned": r.comments,
        "dmsScanned": r.dms,
        "authExpired": r.auth_expired,
        "blockedCaptcha": r.captcha,
        "error": r.message,
    }


async def sync(conn: sqlite3.Connection, cfg: dict[str, Any], platform: str = "all") -> dict[str, Any]:
    """同步一个或全部平台。一个平台失败不影响其他平台；ok 只在全部成功时为 True。"""
    global _running
    pids = [p["id"] for p in PLATFORMS] if platform in ("", "all") else [platform]
    for pid in pids:
        if pid not in SCANNERS:
            raise ValueError(f"不支持的平台：{pid}")
    if _running:
        raise SyncRunning("正在同步，请等这次完成")
    _running = True
    try:
        results = [await _scan_one(conn, pid, cfg) for pid in pids]
    finally:
        _running = False
    return {"ok": all(r["ok"] for r in results), "results": results}
