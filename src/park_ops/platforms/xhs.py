"""小红书：通知里的「评论和@」，以及含陌生人消息的私信。"""
from __future__ import annotations

import asyncio
import re
import sqlite3
import time
from typing import Any

from .. import inbox
from ..catalog import PLATFORM_MAP
from ..cdp_tab import LoginExpired, Tab
from ..timeutil import parse_cn_rel_time
from ._common import Scan, short_id

_HYDRATED_JS = (
    "Boolean(document.readyState === 'complete' && document.querySelectorAll("
    "'section.note-item, #exploreFeeds section, .feeds-container section').length >= 3)"
)
_OPEN_NOTICE_JS = """(() => {
  const a = Array.from(document.querySelectorAll('a')).find(x => (x.getAttribute('href')||'').includes('/notification'));
  if (a) { a.click(); return true; }
  return false;
})()"""
_OPEN_MENTIONS_JS = """(() => {
  const item = Array.from(document.querySelectorAll('.reds-tab-item, .tab-item, div, span, button')).find(e => (e.innerText||'').trim() === '评论和@');
  if (item) { item.click(); return true; }
  return false;
})()"""
_NOTICE_READY_JS = "Boolean(/评论了你的笔记|回复了你的评论|@了你/.test(document.body?.innerText || ''))"
_SYSTEM_SENDERS = {"陌生人消息", "薯条小助手", "小红书官方", "系统通知", "消息通知", "用户已注销"}
_EMPTY_TEXTS = {"我们已相互关注，开始聊天吧", "[表情]", "[图片]"}
_NOTICE_DOM_JS = """(() => {
                          const out = [], seen = new Set();
                          for (const el of document.querySelectorAll('*')) {
                            if (el.children.length === 0 && /评论了你的笔记|回复了你的评论|@了你/.test(el.textContent || '')) {
                              let card = el;
                              for (let i = 0; i < 6 && card.parentElement; i++) {
                                card = card.parentElement;
                                if ((card.innerText || '').includes('回复') && card.parentElement && card.parentElement.children.length >= 2) break;
                              }
                              const lines = (card.innerText || '').split('\\n').map(s => s.trim()).filter(s => s && !/^(回复|你的粉丝|作者)$/.test(s));
                              const metaIdx = lines.findIndex(l => /评论了你的笔记|回复了你的评论|@了你/.test(l));
                              if (metaIdx >= 1 && lines[metaIdx + 1]) {
                                const author = lines[0].replace(/\\s*你的粉丝$/, '').trim();
                                const text = lines.slice(metaIdx + 1).join(' ').trim();
                                const key = author + '::' + text;
                                if (author && text && !seen.has(key)) { seen.add(key); out.push({ authorName: author.slice(0, 40), text: text.slice(0, 280) }); }
                              }
                            }
                          }
                          return out.slice(0, 40);
                        })()"""

_DM_JS = """(async () => {
                      const grab = (isStranger) => Array.from(document.querySelectorAll('.xhs-im-conv-item')).map(el => ({
                        name: (el.querySelector('.xhs-im-conv-item__name')?.innerText || '').trim(),
                        summary: (el.querySelector('.xhs-im-conv-item__summary-text')?.innerText || '').trim(),
                        time: (el.querySelector('.xhs-im-conv-item__time, [class*="time"]')?.innerText || '').trim(),
                        isStranger,
                      })).filter(x => x.name && x.summary);
                      const mainList = grab(false);
                      const strangerBtn = Array.from(document.querySelectorAll('.xhs-im-conv-item')).find(el => (el.innerText || '').includes('陌生人消息'));
                      let strangerList = [];
                      if (strangerBtn) {
                        strangerBtn.click();
                        await new Promise(r => setTimeout(r, 1800));
                        strangerList = grab(true);
                      }
                      return [...strangerList, ...mainList];
                    })()"""


def _messages(bodies: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [m for b in bodies for m in ((b.get("data") or {}).get("message_list") or []) if isinstance(m, dict)]


def _mention_row(m: dict[str, Any]) -> dict[str, Any] | None:
    comment, item = m.get("comment_info") or {}, m.get("item_info") or {}
    text = str(comment.get("content") or m.get("title") or "").strip()
    cid = str(comment.get("id") or m.get("id") or "").strip()
    if not cid or not text:
        return None
    ts = int(m.get("time") or 0)
    return {
        "work_id": str(item.get("id") or "xhs_notif"),
        "comment_id": cid,
        "work_title": str(item.get("content") or item.get("title") or "小红书笔记").strip()[:60],
        "author_name": str((m.get("user_info") or {}).get("nickname") or "小红书用户"),
        "text": text,
        "comment_ts": ts // 1000 if ts > 10**12 else ts,
    }


async def _scan_mentions(conn: sqlite3.Connection, tab: Tab, result: Scan) -> None:
    await tab.goto("https://www.xiaohongshu.com/explore")
    opened = False
    for _ in range(16):  # 等首页渲染完再从站内点进「通知」
        await asyncio.sleep(0.5)
        if "/login" in str(await tab.ev("location.href") or "").lower():
            raise LoginExpired
        if await tab.ev(_HYDRATED_JS):
            await asyncio.sleep(0.8)
            opened = bool(await tab.ev(_OPEN_NOTICE_JS))
            if opened:
                break
    if not opened and not await tab.ev(_OPEN_NOTICE_JS):
        raise RuntimeError("没有找到「通知」入口，页面可能改版了")
    await asyncio.sleep(2.0)
    for _ in range(10):
        if tab.bodies or await tab.ev(_OPEN_MENTIONS_JS):
            break
        await asyncio.sleep(0.8)
    for _ in range(14):
        await asyncio.sleep(0.5)
        if _messages(tab.bodies) or await tab.ev(_NOTICE_READY_JS):
            await asyncio.sleep(0.5)
            break
    rows = [r for m in _messages(tab.bodies) if (r := _mention_row(m))]
    if not rows:  # 接口没拿到时，退回读取页面文字
        rows = [
            {
                "work_id": "xhs_notif",
                "comment_id": short_id("xhs", it["authorName"], it["text"]),
                "work_title": "小红书评论和@",
                "author_name": it["authorName"],
                "text": it["text"],
            }
            for it in (await tab.ev(_NOTICE_DOM_JS) or [])
        ]
    result.comments += inbox.upsert_comments(conn, "xhs", rows)


def _dm_row(it: dict[str, Any], now_ts: int) -> dict[str, Any] | None:
    name, text = str(it.get("name") or "").strip(), str(it.get("summary") or "").strip()
    stranger = bool(it.get("isStranger"))
    if not name or not text or name in _SYSTEM_SENDERS or text in _EMPTY_TEXTS:
        return None
    if "对方账号异常" in text or "已被限制登录" in text:
        return None
    if not stranger and ("群" in name or re.match(r"^[^:：]{1,16}[:：]\s*@", text)):
        return None
    return {
        "thread_id": short_id("xhs", name, size=12),
        "message_id": short_id("xhs", name, text),
        "sender_name": name,
        "text": text,
        "context_summary": "陌生人私信" if stranger else "好友私信",
        "msg_ts": parse_cn_rel_time(str(it.get("time") or ""), now_ts),
        "url": PLATFORM_MAP["xhs"]["dmUrl"],
    }


async def _scan_dms(conn: sqlite3.Connection, tab: Tab, result: Scan) -> None:
    await tab.goto(PLATFORM_MAP["xhs"]["dmUrl"])
    await asyncio.sleep(4.5)
    await tab.check_access(("/login",))
    now_ts = int(time.time())
    rows = [r for it in (await tab.ev(_DM_JS) or []) if (r := _dm_row(it, now_ts))]
    result.dms += inbox.upsert_dms(conn, "xhs", rows)


async def scan(conn: sqlite3.Connection, cfg: dict[str, Any], result: Scan) -> None:
    capture = lambda url, status, mime: "you/mentions" in url and status == 200 and "json" in mime  # noqa: E731
    async with Tab(cfg, capture=capture) as tab:
        try:
            await _scan_mentions(conn, tab, result)
        except LoginExpired:
            raise
        except Exception as exc:  # 评论失败不影响继续取私信
            result.errors.append(f"评论：{exc}")
        await _scan_dms(conn, tab, result)
