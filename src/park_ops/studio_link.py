"""与 Park Studio 对接：推送线索与评论概况，取回作品清单与实收。

归属：评论与线索归 OPS，作品与实收归 Park Studio。只由 OPS 发起请求，Park Studio 不需要知道 OPS 的地址。
同一台电脑会自动读取 ~/.park-studio/link-token；两台电脑时，在设置里填对方地址与令牌。
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
from typing import Any

import httpx

from . import config, db, inbox, migrate

log = logging.getLogger("park_ops.link")
_STATE_KEY, _WORKS_KEY = "studio_link_state", "studio_works"
_INQUIRY_TAGS = ("问价格/咨询", "求合作/对接")
_push_lock = threading.Lock()


def _token(cfg: dict[str, Any]) -> str:
    typed = str(cfg.get("studioToken") or "").strip()
    if typed:
        return typed
    path = migrate.studio_dir() / "link-token"
    return path.read_text(encoding="utf-8").strip() if path.is_file() else ""


def _load(conn: sqlite3.Connection, key: str, default: Any) -> Any:
    row = conn.execute("SELECT v FROM kv WHERE k=?", (key,)).fetchone()
    return json.loads(row["v"]) if row else default


def _save(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute("INSERT OR REPLACE INTO kv(k, v) VALUES (?,?)", (key, json.dumps(value, ensure_ascii=False)))


def state(conn: sqlite3.Connection, cfg: dict[str, Any]) -> dict[str, Any]:
    saved = _load(conn, _STATE_KEY, {"ok": False, "at": "", "error": "", "clients": 0})
    return {**saved, "configured": bool(_token(cfg)), "url": cfg.get("studioUrl")}


def works(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return _load(conn, _WORKS_KEY, [])


def signals(conn: sqlite3.Connection) -> dict[str, Any]:
    """评论概况。Park Studio 的「今天」「经营」「CEO」页据此显示，不再读自己的旧评论表。"""
    rows = inbox.rows(conn, "comment")
    waiting = [r for r in rows if inbox.needs_reply("comment", r) and not r["client_id"]]
    inquiries = [r for r in waiting if r["intent_tag"] in _INQUIRY_TAGS]
    inquiries.sort(key=lambda r: (r["comment_ts"], r["intent_score"]), reverse=True)
    return {
        "scanned": len(rows),
        "highIntent": sum(r["intent"] == "high_intent" for r in rows),
        "replied": sum(inbox.is_replied(r) for r in rows),
        "tierSA": sum(r["lead_tier"] in ("S", "A") for r in rows),
        "tierB": sum(r["lead_tier"] == "B" for r in rows),
        "inquiryCandidates": len(inquiries),
        "materialRequests": sum(r["intent_tag"] == "求清单/教程" for r in waiting),
        "candidates": [
            {
                "platform": r["platform"], "workId": r["work_id"][:120], "workTitle": r["work_title"][:300],
                "commentId": r["comment_id"][:120], "authorName": r["author_name"][:100], "text": r["text"][:1000],
                "commentTs": int(r["comment_ts"] or 0),
            }
            for r in inquiries[:30]
        ],
    }


def _leads(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [
        {
            "uid": r["uid"], "name": r["name"][:100] or "未命名", "niche": (r["niche"] or "")[:100], "stage": r["stage"][:40],
            "expectedAmount": max(0, int(r["amount"] or 0)), "source": (r["source"] or "")[:300],
            "nextStep": (r["next_step"] or "")[:300], "note": (r["note"] or "")[:2000], "platform": r["platform"],
            "workId": r["work_id"][:120], "workTitle": r["work_title"][:300], "commentId": r["comment_id"][:120],
            "studioClientId": r["studio_client_id"],
        }
        for r in conn.execute("SELECT * FROM clients ORDER BY id")
    ]


def _explain(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code == 401:
            return "连接令牌不正确"
        if code == 404:
            return "对方版本太旧，请先更新 Park Studio"
        return f"Park Studio 返回错误（HTTP {code}）"
    if isinstance(exc, httpx.HTTPError):
        return "连不上 Park Studio，请确认它已启动"
    return str(exc) or type(exc).__name__


def sync(conn: sqlite3.Connection, cfg: dict[str, Any] | None = None, *, transport: Any = None) -> dict[str, Any]:
    """推送并取回一次。失败只记录状态，不影响 OPS 自身使用；下次会带上全部线索重试。"""
    cfg = cfg or config.load_config()
    token = _token(cfg)
    if not token:
        return state(conn, cfg)
    with _push_lock:
        leads = _leads(conn)
        result = {"ok": True, "at": db.now_iso(), "error": "", "clients": len(leads)}
        try:
            base = str(cfg.get("studioUrl") or "").rstrip("/")
            with httpx.Client(
                base_url=base, headers={"Authorization": f"Bearer {token}"}, timeout=15.0, trust_env=False, transport=transport
            ) as http:
                pushed = http.put("/api/link/v1/leads", json={"leads": leads, "signals": signals(conn)}).raise_for_status().json()
                catalog = http.get("/api/link/v1/works").raise_for_status().json()
            for r in pushed["leads"]:
                conn.execute(
                    "UPDATE clients SET received_cents=?, consultations=? WHERE uid=?",
                    (int(r["receivedCents"]), int(r["consultations"]), r["uid"]),
                )
            _save(conn, _WORKS_KEY, catalog["works"])
        except Exception as exc:
            conn.rollback()
            previous = _load(conn, _STATE_KEY, {})
            result.update(ok=False, at=previous.get("at", ""), error=_explain(exc))
            log.warning("同步到 Park Studio 失败：%s", result["error"])
        _save(conn, _STATE_KEY, result)
        conn.commit()
    return state(conn, cfg)


class Ticker:
    """后台定时同步，让 Park Studio 新登记的收款自动回到 OPS。"""

    def __init__(self, conn: Any, every_s: float = 600.0) -> None:
        self._conn, self._every, self._stop = conn, every_s, threading.Event()

    def start(self) -> None:
        threading.Thread(target=self._run, name="studio-link", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while True:
            try:
                sync(self._conn)
            except Exception:
                log.exception("后台同步出错")
            if self._stop.wait(self._every):
                return
