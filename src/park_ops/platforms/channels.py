"""视频号：助手后台的评论。私信没有可读取的网页接口，请在页面里查看。"""
from __future__ import annotations

import asyncio
import sqlite3
from typing import Any

from .. import inbox
from ..catalog import PLATFORM_MAP
from ..cdp_tab import LoginExpired, Tab
from ._common import Scan, short_id

_COMMENTS_JS = """(async () => {
          const auth = await fetch('/cgi-bin/mmfinderassistant-bin/auth/auth_data', {
            method: 'POST', credentials: 'include', headers: {'Content-Type': 'application/json'}, body: '{}'
          }).then(r => r.json()).catch(() => null);
          if (!auth) return [{ _failed: true }];
          if (auth.errCode !== 0) {
            return [{ _authExpired: true, errCode: auth.errCode }];
          }
          const cm = await fetch('/cgi-bin/mmfinderassistant-bin/comment/comment_list', {
            method: 'POST', credentials: 'include', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ pageSize: 30, currentPage: 1, reqScene: 7 })
          }).then(r => r.json()).catch(() => null);
          if (!cm || (cm.errCode && cm.errCode !== 0)) return [{ _failed: true }];
          const list = (cm && cm.data && (cm.data.comment || cm.data.commentList || cm.data.list)) || [];
          return list.map(x => ({
            commentId: String(x.commentId || x.id || ''),
            workId: String(x.exportId || x.objectId || 'channels'),
            workTitle: String(x.objectDesc || x.title || '视频号作品').slice(0, 50),
            authorName: String(x.commentNickname || x.nickname || '视频号用户'),
            text: String(x.commentContent || x.content || ''),
            ts: Number(x.commentCreatetime || x.createTime || 0),
          })).filter(x => x.text);
        })()"""


async def scan(conn: sqlite3.Connection, cfg: dict[str, Any], result: Scan) -> None:
    async with Tab(cfg) as tab:
        await tab.goto(PLATFORM_MAP["channels"]["commentUrl"])
        await asyncio.sleep(4.5)
        await tab.check_access(("login",))
        rows = await tab.ev(_COMMENTS_JS) or []
    if rows and rows[0].get("_authExpired"):
        raise LoginExpired
    if rows and rows[0].get("_failed"):
        raise RuntimeError("评论接口没有返回数据")
    result.comments += inbox.upsert_comments(conn, "channels", [
        {
            "work_id": it.get("workId") or "channels",
            "comment_id": it.get("commentId") or short_id("ch", it["authorName"], it["text"]),
            "work_title": it.get("workTitle") or "视频号作品",
            "author_name": it["authorName"],
            "text": it["text"],
            "comment_ts": int(it.get("ts") or 0),
        }
        for it in rows
    ])
