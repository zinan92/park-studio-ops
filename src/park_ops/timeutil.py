"""日期、统计窗口与平台相对时间。"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta


def today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def day_offset(days: int) -> str:
    return (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")


def parse_iso_to_ts(raw: str) -> int:
    s = str(raw or "").strip()
    if not s:
        return 0
    try:
        if s.endswith("Z"):
            return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
        return int(datetime.fromisoformat(s.replace(" ", "T")).timestamp())
    except Exception:
        try:
            return int(datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S").timestamp())
        except Exception:
            return 0


def window_bounds(window: str) -> tuple[int, int, str, str]:
    w = (window or "7d").strip().lower()
    now_dt = datetime.now()
    today_0 = now_dt.replace(hour=0, minute=0, second=0, microsecond=0)
    if w == "today":
        start_dt = today_0
        end_dt = now_dt + timedelta(seconds=1)
    elif w == "yesterday":
        start_dt = today_0 - timedelta(days=1)
        end_dt = today_0
    elif w == "all":
        start_dt = datetime(2020, 1, 1)
        end_dt = now_dt + timedelta(seconds=1)
    else:
        start_dt = today_0 - timedelta(days=6)
        end_dt = now_dt + timedelta(seconds=1)
    return (
        int(start_dt.timestamp()),
        int(end_dt.timestamp()),
        start_dt.strftime("%Y-%m-%d"),
        (end_dt - timedelta(seconds=1)).strftime("%Y-%m-%d"),
    )


def parse_cn_rel_time(label: str, now_ts: int | None = None) -> int:
    now = int(now_ts or time.time())
    s = (label or "").strip()
    if not s:
        return now
    dt = datetime.fromtimestamp(now)
    for pat, mult in ((r"^(\d+)\s*分钟前$", 60), (r"^(\d+)\s*小时前$", 3600), (r"^(\d+)\s*天前$", 86400)):
        m = re.match(pat, s)
        if m:
            return now - int(m.group(1)) * mult
    m = re.match(r"^(?:昨天|昨日)(?:\s+(\d{1,2}):(\d{2}))?$", s)
    if m:
        try:
            return int(dt.replace(hour=int(m.group(1) or 12), minute=int(m.group(2) or 0), second=0, microsecond=0).timestamp() - 86400)
        except Exception:
            return now - 86400
    m = re.match(r"^(\d{1,2}):(\d{2})$", s)
    if m:
        try:
            return int(dt.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0).timestamp())
        except Exception:
            return now
    m = re.match(r"^(?:(\d{4})[-/.])?(\d{1,2})[-/.](\d{1,2})$", s)
    if m:
        try:
            yy = int(m.group(1) or dt.year)
            cand = datetime(yy, int(m.group(2)), int(m.group(3)), 12, 0, 0)
            if not m.group(1) and cand.timestamp() > now + 86400:
                cand = datetime(yy - 1, int(m.group(2)), int(m.group(3)), 12, 0, 0)
            return int(cand.timestamp())
        except Exception:
            return now
    return now
