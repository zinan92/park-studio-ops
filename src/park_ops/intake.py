"""需求问卷：同步线上答卷、登记与跟进阶段。"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from typing import Any

import httpx

from . import clients, config, db
from .catalog import INTAKE_STAGE_MAP

_MAX_PAGES = 50
# 问卷阶段 → 客户阶段
_CLIENT_STAGE = {
    "new": "新线索",
    "wechat_added": "已加微信",
    "paid_199": "¥199 实战群",
    "consult_booked": "已成交 1v1",
    "coaching_closed": "已成交陪跑",
    "archived": "已暂停",
}


def _infer_intake_tier(budget: str, service_mode: str, message: str = "") -> str:
    b = (budget or "").strip()
    m = (message or "").lower()
    if "陪跑" in b or "陪跑" in m:
        return "coaching"
    if service_mode == "consultation" or "一对一" in b or "约时间" in b or "1v1" in m:
        return "consult_1v1"
    if "199" in b or "微信群" in b or "实战群" in b or "199" in m:
        return "paid_199"
    return "free"


@db.atomic
def upsert_lead(
    conn: sqlite3.Connection,
    *,
    lead_id: str = "",
    source: str = "manual",
    name: str,
    wechat: str = "",
    topics: list[str] | None = None,
    message: str = "",
    budget_label: str = "",
    service_mode: str = "demand",
    intent_tier: str = "",
    platform: str = "",
    submitted_at: str = "",
) -> dict[str, Any]:
    clean_name = (name or "").strip()[:60] or "未命名"
    clean_wx = (wechat or "").strip()[:80]
    lid = (lead_id or "").strip() or f"lead_{hashlib.sha1(f'{clean_name}:{clean_wx}:{submitted_at or time.time()}'.encode()).hexdigest()[:12]}"
    topics_list = [str(t).strip() for t in (topics or []) if str(t).strip()][:8]
    tier = (intent_tier or "").strip() or _infer_intake_tier(budget_label, service_mode, message)
    now_iso = db.now_iso()
    sub_at = (submitted_at or "").strip() or now_iso

    ex = conn.execute("SELECT id FROM ops_intake_leads WHERE id=?", (lid,)).fetchone()
    if ex:
        conn.execute(
            """UPDATE ops_intake_leads
               SET name=?, wechat=CASE WHEN ?!='' THEN ? ELSE wechat END,
                   topics_json=?, message=CASE WHEN ?!='' THEN ? ELSE message END,
                   budget_label=CASE WHEN ?!='' THEN ? ELSE budget_label END,
                   service_mode=?, intent_tier=?, updated_at=?
               WHERE id=?""",
            (
                clean_name, clean_wx, clean_wx,
                json.dumps(topics_list, ensure_ascii=False),
                message, message, budget_label, budget_label,
                service_mode or "demand", tier, now_iso, lid,
            ),
        )
    else:
        conn.execute(
            """INSERT INTO ops_intake_leads(
                 id, source, name, wechat, topics_json, message, budget_label,
                 service_mode, intent_tier, stage, amount, platform, client_id,
                 submitted_at, updated_at
               ) VALUES (?,?,?,?,?,?,?,?,?, 'new', 0, ?, NULL, ?, ?)""",
            (
                lid, source or "manual", clean_name, clean_wx,
                json.dumps(topics_list, ensure_ascii=False),
                (message or "").strip()[:2000],
                (budget_label or "").strip()[:80],
                service_mode or "demand",
                tier,
                (platform or "").strip()[:24],
                sub_at, now_iso,
            ),
        )
    return dict(conn.execute("SELECT * FROM ops_intake_leads WHERE id=?", (lid,)).fetchone())


@db.atomic
def update_stage(conn: sqlite3.Connection, lead_id: str, *, stage: str, amount: int | None = None) -> dict[str, Any]:
    """推进跟进阶段。金额只是预计成交额；实收以 Park Studio 里登记了凭证的收款为准。"""
    st = (stage or "new").strip()
    if st not in INTAKE_STAGE_MAP:
        raise ValueError(f"无效阶段：{st}")
    row = conn.execute("SELECT * FROM ops_intake_leads WHERE id=?", (lead_id,)).fetchone()
    if not row:
        raise db.NotFound("未找到该问卷线索")
    meta = INTAKE_STAGE_MAP[st]
    expected = int(row["amount"] or 0)
    if amount is not None and int(amount) >= 0:
        expected = int(amount)
    elif meta["paid"] and expected == 0:
        expected = int(meta["defaultAmount"])

    client_id = row["client_id"]
    if client_id:
        clients.update(conn, client_id, stage=_CLIENT_STAGE[st], amount=expected, next_step=meta["label"])
    elif st not in ("new", "archived"):
        client_id = clients.create(
            conn,
            name=row["name"] or "问卷客户",
            niche="需求问卷",
            stage=_CLIENT_STAGE[st],
            amount=expected,
            source=f"需求问卷 · 微信:{row['wechat']}" if row["wechat"] else "需求问卷",
            next_step=meta["label"],
            note=(row["message"] or "")[:300],
            platform=row["platform"] or "",
            work_id=row["work_id"],
            work_title=row["work_title"],
        )
    conn.execute(
        "UPDATE ops_intake_leads SET stage=?, amount=?, client_id=?, updated_at=? WHERE id=?",
        (st, expected, client_id, db.now_iso(), lead_id),
    )
    return dict(conn.execute("SELECT * FROM ops_intake_leads WHERE id=?", (lead_id,)).fetchone())


@db.atomic
def set_work(conn: sqlite3.Connection, lead_id: str, *, platform: str, work_id: str, work_title: str) -> None:
    """记录这位客户最初是从哪条作品来的。"""
    cur = conn.execute(
        "UPDATE ops_intake_leads SET platform=?, work_id=?, work_title=?, updated_at=? WHERE id=?",
        (platform, work_id, work_title, db.now_iso(), lead_id),
    )
    if not cur.rowcount:
        raise db.NotFound("未找到该问卷线索")
    row = conn.execute("SELECT client_id FROM ops_intake_leads WHERE id=?", (lead_id,)).fetchone()
    if row["client_id"]:
        clients.update(conn, row["client_id"], platform=platform, work_id=work_id, work_title=work_title)


def _error_of(resp: httpx.Response, fallback: str) -> str:
    try:
        return str(resp.json().get("error") or "") or fallback
    except ValueError:
        return fallback


def _fetch_entries(origin: str, password: str) -> tuple[list[dict[str, Any]], int]:
    """登录问卷后台，逐页取回全部答卷。"""
    entries: dict[str, dict[str, Any]] = {}
    with httpx.Client(timeout=15.0, follow_redirects=True) as client:
        r = client.post(
            f"{origin}/api/consultation/session",
            json={"password": password},
            headers={"Origin": origin, "Referer": f"{origin}/consultation-admin"},
        )
        if r.status_code != 200:
            raise RuntimeError(_error_of(r, f"问卷后台登录失败（HTTP {r.status_code}）"))
        total = 0
        for page in range(_MAX_PAGES):
            r = client.get(f"{origin}/api/consultation/admin?page={page}", headers={"Origin": origin})
            if r.status_code != 200:
                raise RuntimeError(f"读取问卷列表失败（HTTP {r.status_code}）")
            data = r.json()
            before = len(entries)
            entries.update({str(e["id"]): e for e in data.get("entries") or [] if isinstance(e, dict) and e.get("id")})
            total = int(data.get("total") or len(entries))
            if len(entries) == before or len(entries) >= total:
                break
    return list(entries.values()), total


@db.atomic
def _record_sync(conn: sqlite3.Connection, count: int) -> None:
    conn.execute("INSERT OR REPLACE INTO kv(k, v) VALUES ('ops_intake_last_sync', ?)", (db.now_iso(),))
    db.log_event(conn, "需求问卷", "同步线上答卷", f"共同步 {count} 份答卷")


def sync_online(conn: sqlite3.Connection, cfg: dict[str, Any], *, password: str = "") -> dict[str, Any]:
    typed = (password or "").strip()
    pwd = typed or str(cfg.get("surveyAdminPassword") or "").strip()
    if not pwd:
        return {"ok": False, "synced": 0, "error": "请先填写问卷后台密码（仅保存在本机配置）"}
    try:
        entries, total = _fetch_entries(str(cfg.get("surveyAdminOrigin") or "").rstrip("/"), pwd)
    except Exception as exc:
        return {"ok": False, "synced": 0, "error": f"同步问卷失败：{exc}"}
    if typed:  # 登录成功后才保存，避免存下输错的密码
        config.save_config({"surveyAdminPassword": typed})
    for e in entries:
        upsert_lead(
            conn,
            lead_id=str(e["id"]),
            source="consultation_web",
            name=str(e.get("name") or "匿名"),
            wechat=str(e.get("wechat") or ""),
            topics=e.get("topics") if isinstance(e.get("topics"), list) else [],
            message=str(e.get("message") or ""),
            budget_label=str(e.get("budget") or ""),
            service_mode=str(e.get("service_mode") or "demand"),
            submitted_at=str(e.get("createdAt") or ""),
        )
    _record_sync(conn, len(entries))
    return {"ok": True, "synced": len(entries), "total": total, "error": ""}
