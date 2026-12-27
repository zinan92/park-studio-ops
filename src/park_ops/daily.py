"""轻量级 AI 日报 RSS 拉取与群发摘要生成器（15 分钟本地磁盘缓存 + 离线兜底）。"""
from __future__ import annotations

import hashlib
import html as _html
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import httpx

from . import config

_RSS_TTL_S = 900.0
_RETRY_AFTER_S = 60.0  # 拉取失败后隔多久再试，避免离线时每次刷新都卡 8 秒
_failed_at: dict[str, float] = {}


def _cache_file(url: str) -> Path:
    d = config.data_dir() / "cache"
    d.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
    return d / f"daily_rss_{h}.xml"


def _fetch_rss_xml(url: str, *, ttl_s: float = _RSS_TTL_S) -> str:
    u = (url or "").strip()
    if not u.startswith(("http://", "https://")):
        return ""
    cache_path = _cache_file(u)
    now = time.time()
    cached = ""
    if cache_path.is_file():
        try:
            age = now - cache_path.stat().st_mtime
            cached = cache_path.read_text(encoding="utf-8", errors="ignore")
            if cached and age < ttl_s:
                return cached
        except OSError:
            cached = ""
    if now - _failed_at.get(u, 0.0) < _RETRY_AFTER_S:
        return cached
    try:
        with httpx.Client(timeout=8.0, follow_redirects=True) as client:
            resp = client.get(u, headers={"User-Agent": "ParkStudioOPS/0.1 (+https://github.com/zinan92/park-studio-ops)"})
            if resp.status_code == 200 and "<rss" in resp.text[:500].lower():
                cache_path.write_text(resp.text, encoding="utf-8")
                _failed_at.pop(u, None)
                return resp.text
    except Exception:
        pass
    _failed_at[u] = now
    return cached


def _strip_tags(raw: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", raw or "")
    txt = _html.unescape(txt)
    return re.sub(r"\s+", " ", txt).strip()


def _extract_bullets_from_html(desc_html: str) -> list[str]:
    """从 RSS 富文本 HTML 中按分区提取 3–4 条去重的真实快讯标题。"""
    if not desc_html:
        return []
    bullets: list[str] = []
    seen_titles: set[str] = set()
    # 按 <h3> 分区拆开，每个分区挑 1 条有信息量的链接标题（忽略长标题型 h3）
    chunks = re.split(r"(?i)<h3[^>]*>", desc_html)
    for chunk in chunks[1:]:
        m_sec = re.match(r"^(.*?)</h3>", chunk, re.I | re.S)
        raw_sec = _strip_tags(m_sec.group(1)) if m_sec else ""
        sec_name = raw_sec if (2 <= len(raw_sec) <= 10) else ""
        links = re.findall(r"<a\b[^>]*>(.*?)</a>", chunk, re.I | re.S)
        for lk in links:
            t = _strip_tags(lk)
            norm_key = t.lower()[:32]
            if len(t) < 12 or norm_key in seen_titles or re.search(r"last chance|discount|off today|完整阅读|原文", t, re.I):
                continue
            seen_titles.add(norm_key)
            prefix = f"[{sec_name}] " if sec_name else ""
            bullets.append(f"{prefix}{t[:68]}")
            break
        if len(bullets) >= 4:
            break
    if not bullets:
        for lk in re.findall(r"<a\b[^>]*>(.*?)</a>", desc_html, re.I | re.S):
            t = _strip_tags(lk)
            norm_key = t.lower()[:32]
            if len(t) >= 12 and norm_key not in seen_titles and not re.search(r"last chance|discount", t, re.I):
                seen_titles.add(norm_key)
                bullets.append(t[:72])
                if len(bullets) >= 4:
                    break
    return bullets


def build_group_daily_pack(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """拉取最新一期 AI 日报，生成直接可发抖音群/小红书群的精简版文案。"""
    c = cfg or config.load_config()
    feed_url = str(c.get("newsletterFeedUrl") or "https://park-ai-intel.com/newsletter/feed.xml").strip()
    daily_url = str(c.get("dailyPublicUrl") or "https://park-ai-intel.com/newsletter/").strip()
    survey_url = str(c.get("surveyUrl") or "https://park-ai-intel.com/consultation").strip()
    today = datetime.now().strftime("%Y-%m-%d")

    if c.get("newsletterFeedEnabled", True) and feed_url:
        xml_text = _fetch_rss_xml(feed_url)
        if xml_text:
            try:
                start = xml_text.find("<rss")
                root = ET.fromstring(xml_text[start:] if start >= 0 else xml_text)
                item = root.find("./channel/item")
                if item is not None:
                    title = (item.findtext("title") or "").strip() or f"每日 AI 情报 · {today}"
                    link = (item.findtext("link") or "").strip() or daily_url
                    pub = (item.findtext("pubDate") or "").strip()
                    day = today
                    m_day = re.search(r"(20\d{2}-\d{2}-\d{2})", f"{link} {title}")
                    if m_day:
                        day = m_day.group(1)
                    elif pub:
                        try:
                            day = parsedate_to_datetime(pub).strftime("%Y-%m-%d")
                        except Exception:
                            pass
                    desc = (
                        item.findtext("{http://purl.org/rss/1.0/modules/content/}encoded")
                        or item.findtext("description")
                        or ""
                    )
                    bullets = _extract_bullets_from_html(desc)
                    lines = [f"【Park 每日 AI 日报 · {day}】"]
                    for idx, b in enumerate(bullets, 1):
                        lines.append(f"{idx}. {b}")
                    lines.append("")
                    lines.append(f"完整深读：{link}")
                    lines.append("有具体项目/自媒体变现卡点想聊，群公告里随时填 1 分钟需求表。")
                    return {
                        "day": day,
                        "title": title,
                        "bullets": bullets,
                        "url": link,
                        "draft": "\n".join(lines),
                        "source": "rss",
                    }
            except Exception:
                pass

    draft = (
        f"【Park 每日 AI 日报 · {today}】\n"
        f"今天的 AI 情报已更新，完整阅读：{daily_url}\n\n"
        f"有具体自媒体/业务变现卡点，随时填群公告里的 1 分钟需求表：{survey_url}"
    )
    return {
        "day": today,
        "title": f"每日 AI 情报 · {today}",
        "bullets": [],
        "url": daily_url,
        "draft": draft,
        "source": "fallback",
    }
