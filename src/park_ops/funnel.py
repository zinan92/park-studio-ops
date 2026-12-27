"""运营漏斗：互动 → 回复 → 粉丝群 → 日报与问卷 → 成交。"""
from __future__ import annotations

import json
import sqlite3
import time
from typing import Any

from . import daily, inbox
from .catalog import GROUP_PLATFORMS, INTAKE_STAGE_MAP, INTAKE_STAGES
from .timeutil import day_offset, parse_iso_to_ts, today_str, window_bounds

WINDOWS = ("today", "yesterday", "7d", "all")
_LEADS_SHOWN = 200


def survey_pack(cfg: dict[str, Any]) -> list[dict[str, str]]:
    survey_url = str(cfg.get("surveyUrl") or "https://park-ai-intel.com/consultation").strip()
    return [
        {
            "id": "regular",
            "label": "日常需求征集（温和提醒）",
            "text": (
                "群里新来的同学大家好～\n"
                "平时除了每天的 AI 日报和 Park Studio 开源工具，如果你手头有具体业务/自媒体变现卡点，"
                "或者想进 ¥199 微信实战群跟跑，直接花 1 分钟填一下这个需求表：\n"
                f"{survey_url}\n"
                "写清楚你现在做什么、卡在哪里、留好微信号，合适的话我会主动加你聊。"
            ),
        },
        {
            "id": "slots",
            "label": "本周 1v1 诊断名额（促转化）",
            "text": (
                "本周开放 2 个 1v1 诊断名额，重点帮你理清两件事：① 能收钱的后端产品结构 ② 可执行的前端内容获客路径。\n"
                "有现成技能/业务、想少走弯路的同学，先填下这份 1 分钟需求表写清现状并留微信号：\n"
                f"{survey_url}\n"
                "我看完背景后优先通过微信联系约时间。"
            ),
        },
    ]


def _interactions(conn: sqlite3.Connection, w: str, start: int, end: int) -> dict[str, Any]:
    recv = {"comment": 0, "dm": 0}
    need = handled = 0
    for kind in recv:
        for r in inbox.rows(conn, kind):
            ts = int((r["msg_ts"] if kind == "dm" else r["comment_ts"]) or 0) or parse_iso_to_ts(r["collected_at"])
            if start <= ts < end:
                recv[kind] += 1
                need += inbox.needs_reply(kind, r)
            replied_ts = parse_iso_to_ts(r["replied_at"] or "")
            # 旧数据可能只有「已回」没有时间，只计入累计
            handled += (start <= replied_ts < end) if replied_ts else (w == "all" and inbox.is_replied(r))
    total = sum(recv.values())
    return {
        "received": {"total": total, "comments": recv["comment"], "dms": recv["dm"], "needsReply": need},
        "handled": {"total": handled, "replyRate": round(handled * 100 / total, 1) if total else 0.0},
    }


def _joined(hist: list[tuple[str, int]], current: int, w: str, start_day: str) -> tuple[int, int]:
    """(今日新增, 所选窗口新增)，由每日人数快照相减得到。"""
    if len(hist) < 2:
        return 0, 0
    today, yesterday = today_str(), day_offset(1)
    by_day = dict(hist)

    def gain(day: str, value: int | None) -> int:
        before = [n for d, n in hist if d < day]
        return max(0, value - before[-1]) if before and value is not None else 0

    today_gain = gain(today, by_day.get(today, current))
    if w == "today":
        return today_gain, today_gain
    if w == "yesterday":
        return today_gain, gain(yesterday, by_day.get(yesterday))
    if w == "all":
        return today_gain, max(0, current - hist[0][1])
    before = [n for d, n in hist if d < start_day]
    return today_gain, max(0, current - (before[-1] if before else hist[0][1]))


def _days_since(iso: str) -> int | None:
    ts = parse_iso_to_ts(iso)
    return max(0, int((time.time() - ts) // 86400)) if ts else None


def _groups(conn: sqlite3.Connection, w: str, start_day: str) -> list[dict[str, Any]]:
    snaps: dict[str, list[tuple[str, int]]] = {}
    for r in conn.execute("SELECT group_id, day, member_count FROM ops_group_snapshots ORDER BY day"):
        snaps.setdefault(r["group_id"], []).append((r["day"], int(r["member_count"] or 0)))
    out = []
    for g in conn.execute("SELECT * FROM ops_groups ORDER BY tier, member_count DESC, updated_at DESC"):
        meta = GROUP_PLATFORMS.get(g["platform"], GROUP_PLATFORMS["douyin"])
        today_delta, window_delta = _joined(snaps.get(g["id"], []), int(g["member_count"]), w, start_day)
        out.append({
            "id": g["id"],
            "platform": g["platform"],
            "platformName": meta["name"],
            "openUrl": meta["openUrl"],
            "name": g["name"],
            "tier": g["tier"],
            "memberCount": int(g["member_count"]),
            "todayDelta": today_delta,
            "windowDelta": window_delta,
            "entryHint": g["entry_hint"],
            "dailyEnabled": bool(g["daily_enabled"]),
            "surveyIntervalDays": int(g["survey_interval_days"]),
            "dailySentToday": g["last_daily_sent_at"].startswith(today_str()),
            "lastDailySentAt": g["last_daily_sent_at"],
            "lastSurveySentAt": g["last_survey_sent_at"],
            "daysSinceSurvey": _days_since(g["last_survey_sent_at"]),
        })
    return out


def _cadence(conn: sqlite3.Connection, cfg: dict[str, Any], groups: list[dict[str, Any]]) -> dict[str, Any]:
    targets = [g for g in groups if g["dailyEnabled"]]
    sent = sum(g["dailySentToday"] for g in targets)
    # 还没登记任何群时，按「整体打卡」记录判断
    sent_overall = bool(conn.execute(
        "SELECT 1 FROM ops_group_broadcasts WHERE kind='daily' AND day=? LIMIT 1", (today_str(),)
    ).fetchone())
    last_survey = max((g["lastSurveySentAt"] for g in groups), default="")
    if not last_survey:
        row = conn.execute("SELECT sent_at FROM ops_group_broadcasts WHERE kind='survey' ORDER BY id DESC LIMIT 1").fetchone()
        last_survey = row["sent_at"] if row else ""
    interval, since = max(1, int(cfg.get("surveyIntervalDays") or 3)), _days_since(last_survey)
    pack = daily.build_group_daily_pack(cfg)
    return {
        "dailyDate": pack["day"],
        "dailyTitle": pack["title"],
        "dailyBullets": pack["bullets"],
        "dailyUrl": pack["url"],
        "dailyDraft": pack["draft"],
        "dailySentToday": sent if targets else int(sent_overall),
        "dailyTargetGroups": len(targets),
        "dailyDone": sent >= len(targets) if targets else sent_overall,
        "surveyUrl": str(cfg.get("surveyUrl") or ""),
        "surveyIntervalDays": interval,
        "surveyDaysSince": since,
        "surveyDue": since is None or since >= interval,
        "lastSurveyAt": last_survey,
        "surveyDrafts": survey_pack(cfg),
    }


def _lead(r: sqlite3.Row) -> dict[str, Any]:
    try:
        topics = json.loads(r["topics_json"] or "[]")
    except ValueError:
        topics = []
    return {
        "id": r["id"],
        "source": r["source"],
        "name": r["name"],
        "wechat": r["wechat"],
        "topics": topics if isinstance(topics, list) else [],
        "message": r["message"],
        "budgetLabel": r["budget_label"],
        "serviceMode": r["service_mode"],
        "intentTier": r["intent_tier"],
        "stage": r["stage"],
        "stageLabel": INTAKE_STAGE_MAP.get(r["stage"], INTAKE_STAGES[0])["label"],
        "amount": int(r["amount"] or 0),
        "receivedCents": int(r["received_cents"] or 0),
        "platform": r["platform"],
        "workId": r["work_id"],
        "workTitle": r["work_title"],
        "submittedAt": r["submitted_at"],
    }


def _intake(conn: sqlite3.Connection, rows: list[sqlite3.Row], start: int, end: int) -> dict[str, Any]:
    n = {s["id"]: 0 for s in INTAKE_STAGES}
    expected = 0
    for r in rows:
        n[r["stage"]] = n.get(r["stage"], 0) + 1
        if INTAKE_STAGE_MAP.get(r["stage"], {}).get("paid"):
            expected += int(r["amount"] or 0)
    received = conn.execute("SELECT COALESCE(SUM(received_cents),0) FROM clients").fetchone()[0]
    last = conn.execute("SELECT v FROM kv WHERE k='ops_intake_last_sync'").fetchone()
    return {
        "windowCount": sum(start <= parse_iso_to_ts(r["submitted_at"]) < end for r in rows),
        "totalCount": len(rows),
        "newCount": n["new"],
        "wechatAddedCount": n["wechat_added"],
        "paid199Count": n["paid_199"],
        "consultCount": n["consult_booked"],
        "coachingCount": n["coaching_closed"],
        "closedCount": n["paid_199"] + n["consult_booked"] + n["coaching_closed"],
        "expectedTotal": expected,  # 按阶段估算，元
        "receivedCents": int(received),  # Park Studio 里登记了凭证的收款，分
        "lastSyncAt": last["v"] if last else "",
    }


def build(conn: sqlite3.Connection, cfg: dict[str, Any], *, window: str = "7d") -> dict[str, Any]:
    w = window if window in WINDOWS else "7d"
    start, end, start_day, end_day = window_bounds(w)
    flow = _interactions(conn, w, start, end)
    groups = _groups(conn, w, start_day)
    local = [g for g in groups if g["tier"] != "paid_199"]
    joined, handled = sum(g["windowDelta"] for g in local), flow["handled"]["total"]
    leads = conn.execute(
        """SELECT i.*, c.received_cents FROM ops_intake_leads i LEFT JOIN clients c ON c.id=i.client_id
           ORDER BY i.submitted_at DESC, i.updated_at DESC"""
    ).fetchall()
    return {
        "window": w,
        "windowRange": {"startDay": start_day, "endDay": end_day},
        "stages": {
            **flow,
            "groups": {
                "totalGroups": len(groups),
                "localGroups": len(local),
                "paidGroups": len(groups) - len(local),
                "totalMembers": sum(g["memberCount"] for g in groups),
                "localMembers": sum(g["memberCount"] for g in local),
                "joinedDelta": joined,
                "joinRate": round(joined * 100 / handled, 1) if handled and joined else 0.0,
            },
            "cadence": _cadence(conn, cfg, groups),
            "intake": _intake(conn, leads, start, end),
        },
        "groups": groups,
        "leads": [_lead(r) for r in leads[:_LEADS_SHOWN]],
        "stageOptions": list(INTAKE_STAGES),
    }
