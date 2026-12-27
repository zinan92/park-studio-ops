"""粉丝群登记、人数快照、日报与问卷打卡，以及从浏览器发现群。"""
from __future__ import annotations

import asyncio
import hashlib
import sqlite3
from typing import Any

from . import db
from .catalog import GROUP_PLATFORMS
from .cdp_tab import LoginExpired, Tab
from .timeutil import today_str

_OWNER_HINTS = ("park", "工作台", "ai世界", "ai 日报", "粉丝群", "一人公司")
_DOUYIN_GROUPS_JS = """(async () => {
                  const tab = Array.from(document.querySelectorAll('div, span, button')).find(e => (e.innerText || '').trim() === '群消息');
                  if (tab) { tab.click(); await new Promise(r => setTimeout(r, 1400)); }
                  const out = [], seen = new Set();
                  for (const el of document.querySelectorAll('div, li')) {
                    const txt = (el.innerText || '').trim();
                    if (!txt || txt.length > 90 || !txt.includes('\\n')) continue;
                    const lines = txt.split('\\n').map(s => s.trim()).filter(Boolean);
                    const name = lines[0] || '';
                    if (name.length >= 2 && name.length <= 36 && !/^(全部|朋友私信|陌生人私信|群消息|全选|私信管理|\\d+|\\d{2}-\\d{2})$/.test(name)) {
                      if (!seen.has(name) && lines.some(l => /^\\d{2}-\\d{2}$|^\\d{1,2}:\\d{2}$|昨天|刚刚|新类型消息/.test(l))) {
                        seen.add(name);
                        const m = txt.match(/[（(](\\d{1,5})[)）]/);
                        out.push({ name, memberCount: m ? parseInt(m[1], 10) : null });
                      }
                    }
                  }
                  return out.slice(0, 20);
                })()"""

_XHS_GROUPS_JS = """(() => {
                  const out = [];
                  for (const el of document.querySelectorAll('.xhs-im-conv-item')) {
                    const name = (el.querySelector('.xhs-im-conv-item__name')?.innerText || '').trim();
                    const summ = (el.querySelector('.xhs-im-conv-item__summary-text')?.innerText || '').trim();
                    if (name && (name.includes('群') || /^[^:：]{1,16}[:：]\\s/.test(summ))) {
                      const m = name.match(/[（(](\\d{1,5})[)）]/);
                      out.push({ name, memberCount: m ? parseInt(m[1], 10) : null });
                    }
                  }
                  return out.slice(0, 15);
                })()"""


@db.atomic
def upsert_group(
    conn: sqlite3.Connection,
    *,
    platform: str,
    name: str,
    group_id: str = "",
    tier: str = "free_local",
    member_count: int | None = None,
    entry_hint: str = "",
    daily_enabled: bool | None = None,
    survey_interval_days: int | None = None,
) -> dict[str, Any]:
    pid = (platform or "douyin").strip().lower()
    if pid not in GROUP_PLATFORMS:
        pid = "douyin"
    clean_name = (name or "").strip()[:60]
    if not clean_name:
        raise ValueError("群名称不能为空")
    gid = (group_id or "").strip() or f"{pid}_{hashlib.sha1(f'{pid}:{clean_name}'.encode()).hexdigest()[:10]}"
    tier_val = "paid_199" if tier == "paid_199" or pid == "wechat" else "free_local"
    now_iso = db.now_iso()
    today = today_str()

    ex = conn.execute("SELECT * FROM ops_groups WHERE id=?", (gid,)).fetchone()
    if ex:
        new_count = int(member_count) if member_count is not None and int(member_count) >= 0 else int(ex["member_count"] or 0)
        new_daily = int(1 if daily_enabled else 0) if daily_enabled is not None else int(ex["daily_enabled"] or 1)
        new_interval = max(1, int(survey_interval_days)) if survey_interval_days is not None else int(ex["survey_interval_days"] or 3)
        new_hint = entry_hint if entry_hint != "" else str(ex["entry_hint"] or "")
        conn.execute(
            """UPDATE ops_groups
               SET platform=?, name=?, tier=?, member_count=?, entry_hint=?,
                   daily_enabled=?, survey_interval_days=?, updated_at=?
               WHERE id=?""",
            (pid, clean_name, tier_val, new_count, new_hint, new_daily, new_interval, now_iso, gid),
        )
    else:
        new_count = max(0, int(member_count or 0))
        new_daily = 1 if (daily_enabled is None or daily_enabled) else 0
        new_interval = max(1, int(survey_interval_days or 3))
        conn.execute(
            """INSERT INTO ops_groups(
                 id, platform, name, tier, member_count, entry_hint,
                 daily_enabled, survey_interval_days, last_daily_sent_at, last_survey_sent_at,
                 created_at, updated_at
               ) VALUES (?,?,?,?,?,?,?,?, '', '', ?, ?)""",
            (gid, pid, clean_name, tier_val, new_count, entry_hint, new_daily, new_interval, now_iso, now_iso),
        )

    if member_count is not None and int(member_count) >= 0:
        conn.execute(
            """INSERT INTO ops_group_snapshots(group_id, day, member_count, recorded_at)
               VALUES (?,?,?,?)
               ON CONFLICT(group_id, day) DO UPDATE SET
                 member_count=excluded.member_count, recorded_at=excluded.recorded_at""",
            (gid, today, int(member_count), now_iso),
        )
    return dict(conn.execute("SELECT * FROM ops_groups WHERE id=?", (gid,)).fetchone())


@db.atomic
def delete_group(conn: sqlite3.Connection, group_id: str) -> bool:
    gid = (group_id or "").strip()
    if not gid:
        return False
    conn.execute("DELETE FROM ops_group_snapshots WHERE group_id=?", (gid,))
    conn.execute("DELETE FROM ops_group_broadcasts WHERE group_id=?", (gid,))
    cur = conn.execute("DELETE FROM ops_groups WHERE id=?", (gid,))
    return cur.rowcount > 0


@db.atomic
def record_broadcast(
    conn: sqlite3.Connection,
    *,
    kind: str,
    group_ids: list[str] | None = None,
    title: str = "",
    content: str = "",
) -> dict[str, Any]:
    k = "survey" if (kind or "").strip().lower() == "survey" else "daily"
    today = today_str()
    now_iso = db.now_iso()
    if group_ids:
        targets = [g.strip() for g in group_ids if g and g.strip()]
    else:
        rows = conn.execute("SELECT id FROM ops_groups WHERE daily_enabled=1 OR tier='free_local'").fetchall()
        targets = [str(r["id"]) for r in rows]
    if not targets:
        targets = ["__all__"]

    for gid in targets:
        conn.execute(
            "INSERT INTO ops_group_broadcasts(group_id, kind, day, title, content, sent_at) VALUES (?,?,?,?,?,?)",
            (gid, k, today, (title or "")[:120], (content or "")[:2000], now_iso),
        )
        if gid != "__all__":
            col = "last_survey_sent_at" if k == "survey" else "last_daily_sent_at"
            conn.execute(f"UPDATE ops_groups SET {col}=?, updated_at=? WHERE id=?", (now_iso, now_iso, gid))
    db.log_event(conn, "粉丝群", "打卡群发日报" if k == "daily" else "打卡群发问卷", f"{len(targets)} 个群 · {today}")
    return {"ok": True, "kind": k, "count": len(targets), "day": today}


async def _read_douyin(tab: Tab) -> list[dict[str, Any]]:
    await tab.goto(GROUP_PLATFORMS["douyin"]["openUrl"])
    for _ in range(18):
        await asyncio.sleep(0.8)
        txt = str(await tab.ev("document.body?.innerText || ''") or "")
        if "群消息" in txt and "加载中，请稍候" not in txt:
            break
    await tab.check_access(("login", "passport"))
    return await tab.ev(_DOUYIN_GROUPS_JS) or []


async def _read_xhs(tab: Tab) -> list[dict[str, Any]]:
    await tab.goto(GROUP_PLATFORMS["xhs"]["openUrl"])
    await asyncio.sleep(4.0)
    await tab.check_access(("/login",))
    return await tab.ev(_XHS_GROUPS_JS) or []


async def discover(conn: sqlite3.Connection, cfg: dict[str, Any]) -> dict[str, Any]:
    """在专用 Chrome 里读取抖音与小红书的群列表，登记名称像自己群的那些。"""
    found: list[dict[str, Any]] = []
    errors: list[str] = []
    async with Tab(cfg) as tab:
        for pid, read in (("douyin", _read_douyin), ("xhs", _read_xhs)):
            try:
                for g in await read(tab):
                    name = str(g.get("name") or "").strip()
                    if name and any(h in name.lower() for h in _OWNER_HINTS):
                        found.append({"platform": pid, "name": name, "memberCount": g.get("memberCount")})
            except LoginExpired:
                errors.append(f"{GROUP_PLATFORMS[pid]['name']}：登录已过期")
            except Exception as exc:
                errors.append(f"{GROUP_PLATFORMS[pid]['name']}：{exc}")
    for g in found:
        upsert_group(conn, platform=g["platform"], name=g["name"], member_count=g["memberCount"])
    return {"ok": not errors, "discovered": len(found), "groups": found, "error": "；".join(errors)}
