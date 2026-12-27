"""抖音：创作者中心的评论与私信。"""
from __future__ import annotations

import asyncio
import sqlite3
from typing import Any

from .. import inbox
from ..catalog import DOUYIN_COMMENT_URL, PLATFORM_MAP
from ..cdp_tab import CaptchaBlocked, LoginExpired, Tab
from ._common import Scan, short_id

_LOGIN = ("login", "passport")
_LIST_KEYS = ("comment_info_list", "comments", "comment_list")
_SCROLL_JS = """(() => {
  window.scrollTo(0, document.body.scrollHeight);
  for (const el of document.querySelectorAll('div, main, section')) {
    if (el.scrollHeight > el.clientHeight + 100 && el.clientHeight > 200) el.scrollTop = el.scrollHeight;
  }
})()"""
_CAPTCHA_JS = (
    "Boolean(document.querySelector('#captcha_container, .captcha_verify_container')"
    " || /请完成下列验证|安全验证/.test(document.body.innerText || ''))"
)
_DM_JS = """(() => {
              const out = [];
              const seen = new Set();
              for (const el of document.querySelectorAll('[class*="conversation"], [class*="session"], [class*="chat-item"], li')) {
                const txt = (el.innerText || '').trim();
                if (!txt || txt.length < 3 || txt.length > 260) continue;
                const lines = txt.split('\\n').map(s => s.trim()).filter(Boolean);
                if (lines.length < 2) continue;
                const name = lines[0];
                if (/^(全部|未读|朋友私信|陌生人私信|群消息|全选|私信管理|消息|系统通知|已读)$/.test(name)) continue;
                if (name.includes('群') || name.includes('团') || name.includes('AI世界')) continue;
                const body = lines.slice(1).filter(l => !/^\\d{1,2}[:\\-]\\d{2}$|^\\d{2}-\\d{2}$|^昨天$|^刚刚$|^\\d+$/.test(l)).join(' ');
                if (!body || body.includes('新类型消息') || body === '消息已撤回') continue;
                const key = name + '::' + body;
                if (seen.has(key)) continue;
                seen.add(key);
                out.push({ senderName: name.slice(0, 40), text: body.slice(0, 240) });
                if (out.length >= 25) break;
              }
              return out;
            })()"""


def _collect(bodies: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for body in bodies:
        for box in (body, body.get("data")):
            if not isinstance(box, dict):
                continue
            for key in _LIST_KEYS:
                for c in box.get(key) or []:
                    cid = str(c.get("cid") or c.get("comment_id") or c.get("id") or "") if isinstance(c, dict) else ""
                    if cid:
                        found[cid] = c
    return found


def _row(cid: str, c: dict[str, Any]) -> dict[str, Any]:
    user = c.get("user") or {}
    return {
        "work_id": str(c.get("aweme_id") or "douyin_latest"),
        "comment_id": cid,
        "work_title": str(c.get("item_title") or "抖音作品"),
        "author_name": str(user.get("nickname") or "抖音用户"),
        "author_bio": str(user.get("signature") or ""),
        "ip_label": str(c.get("ip_label") or ""),
        "text": str(c.get("text") or ""),
        "digg_count": int(c.get("digg_count") or 0),
        "reply_count": int(c.get("reply_comment_total") or c.get("reply_count") or 0),
        "comment_ts": int(c.get("create_time") or 0),
    }


async def _scan_comments(conn: sqlite3.Connection, cfg: dict[str, Any], scan: Scan, max_scrolls: int = 18) -> None:
    async with Tab(cfg, capture=lambda url, _status, _mime: "comment/list" in url) as tab:
        await tab.goto(DOUYIN_COMMENT_URL)
        ready = False
        for _ in range(15):
            await asyncio.sleep(1.0)
            href = str(await tab.ev("location.href") or "").lower()
            if any(h in href for h in _LOGIN):
                raise LoginExpired
            txt = str(await tab.ev("document.body ? document.body.innerText.slice(0, 600) : ''") or "")
            if ("选择作品" in txt or "评论管理" in txt) and "加载中" not in txt:
                ready = True
                break
        await asyncio.sleep(1.5)
        await tab.ev("""(() => {
          const el = [...document.querySelectorAll('button, span, div')].find(e => (e.innerText||'').trim() === '选择作品');
          if (el) el.click();
        })()""")
        await asyncio.sleep(2.0)
        await tab.ev("""(() => {
          const target = document.querySelector('.creator-unified-work, [class*="work-item"]');
          if (target) target.click();
        })()""")
        await asyncio.sleep(2.5)
        captcha, stale, seen = False, 0, len(tab.bodies)
        for _ in range(max_scrolls):
            if await tab.ev(_CAPTCHA_JS):
                captcha = True
                break
            await tab.ev(_SCROLL_JS)
            await asyncio.sleep(1.1)
            stale = 0 if len(tab.bodies) > seen else stale + 1
            seen = len(tab.bodies)
            if stale >= 3:
                break
        if not ready and not tab.bodies and not captcha:
            raise RuntimeError("评论管理页没有加载出来，页面可能改版了")
        scan.comments += inbox.upsert_comments(conn, "douyin", [_row(k, v) for k, v in _collect(tab.bodies).items()])
        if captcha:
            raise CaptchaBlocked


async def _scan_dms(conn: sqlite3.Connection, cfg: dict[str, Any], scan: Scan) -> None:
    url = PLATFORM_MAP["douyin"]["dmUrl"]
    async with Tab(cfg) as tab:
        await tab.goto(url)
        await asyncio.sleep(5.5)
        await tab.check_access(_LOGIN)
        rows = await tab.ev(_DM_JS) or []
    scan.dms += inbox.upsert_dms(conn, "douyin", [
        {
            "thread_id": short_id("douyin", it["senderName"], size=12),
            "message_id": short_id("douyin", it["senderName"], it["text"]),
            "sender_name": it["senderName"],
            "text": it["text"],
            "context_summary": "抖音私信",
            "url": url,
        }
        for it in rows
    ])


async def scan(conn: sqlite3.Connection, cfg: dict[str, Any], result: Scan) -> None:
    try:
        await _scan_comments(conn, cfg, result)
    except (LoginExpired, CaptchaBlocked):
        raise
    except Exception as exc:  # 评论失败不影响继续取私信
        result.errors.append(f"评论：{exc}")
    await _scan_dms(conn, cfg, result)
