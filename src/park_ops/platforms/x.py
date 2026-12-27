"""X：提及与回复。"""
from __future__ import annotations

import asyncio
import re
import sqlite3
from typing import Any

from .. import inbox
from ..catalog import PLATFORM_MAP
from ..cdp_tab import Tab
from ._common import Scan, short_id

_MENTIONS_JS = """(() => {
          const out = [];
          for (const art of Array.from(document.querySelectorAll('article')).slice(0, 35)) {
            const lines = (art.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean);
            if (lines.length < 2) continue;
            const handleIdx = lines.findIndex(l => /^@[A-Za-z0-9_]+$/.test(l));
            const statusLink = art.querySelector('a[href*="/status/"]');
            const href = statusLink ? statusLink.getAttribute('href') : '';
            let author = lines[0] || '';
            let bodyLines = [];
            if (handleIdx >= 0) {
              author = lines.slice(0, handleIdx).join(' ').trim() || lines[handleIdx];
              bodyLines = lines.slice(handleIdx + 1).filter(l =>
                !/^(·|Replying to|@[A-Za-z0-9_]+|Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|\\d+[smhd]?|\\d+)$/i.test(l)
                && !/^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\\s+\\d+/i.test(l)
                && !/^Replying to /i.test(l)
              );
            } else {
              const nameEl = art.querySelector('[data-testid="User-Name"]');
              const txtEl = art.querySelector('[data-testid="tweetText"]');
              author = (nameEl?.innerText || lines[0] || '').split('\\n')[0].trim();
              bodyLines = txtEl ? [(txtEl.innerText || '').trim()] : lines.slice(1);
            }
            const text = bodyLines.join(' ').replace(/\\s+\\d+(?:\\s+\\d+)*$/, '').trim();
            if (author && text && text.length >= 2) {
              out.push({ authorName: author.slice(0, 48), text: text.slice(0, 320), href });
            }
          }
          return out;
        })()"""


async def scan(conn: sqlite3.Connection, cfg: dict[str, Any], result: Scan) -> None:
    async with Tab(cfg) as tab:
        await tab.goto(PLATFORM_MAP["x"]["commentUrl"])
        await asyncio.sleep(6.0)
        await tab.check_access(("/i/flow/login", "/login"))
        rows = await tab.ev(_MENTIONS_JS) or []
        if not rows and not await tab.ev("Boolean(document.querySelector('[data-testid=\"primaryColumn\"]'))"):
            raise RuntimeError("提及页没有加载出来，页面可能改版了")
    out = []
    for it in rows:
        m = re.search(r"/status/(\d+)", str(it.get("href") or ""))
        out.append({
            "work_id": "x_mentions",
            "comment_id": m.group(1) if m else short_id("x", it["authorName"], it["text"]),
            "work_title": "X 提及与回复",
            "author_name": it["authorName"],
            "text": it["text"],
        })
    result.comments += inbox.upsert_comments(conn, "x", out)
