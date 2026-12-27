"""评论与私信：入库、收件箱、草稿与处理状态。"""
from __future__ import annotations

import sqlite3
import time
from typing import Any

from . import clients, db
from .catalog import PLATFORM_MAP, PLATFORMS
from .classify import (
    build_personalized_reply,
    check_reply_compliance,
    classify_boss_tier,
    classify_comment,
    classify_dm,
    comment_needs_reply,
    extract_bio_tag,
    is_generic_boilerplate,
)

DEFAULT_LIMIT = 60  # 每个平台、每种状态一次取多少条；数字统计不受它影响
_DONE = ("replied", "converted")
_TABLES = {
    "dm": ("dm_messages", "thread_id", "message_id"),
    "comment": ("comment_leads", "work_id", "comment_id"),
}
# 平台没给出具体作品时使用的占位编号，不能当作归因依据
_PLACEHOLDER_WORKS = {"xhs", "douyin", "channels", "x", "douyin_latest", "xhs_notif", "x_mentions"}


# ---------- 入库 ----------

@db.atomic
def upsert_comments(conn: sqlite3.Connection, platform: str, rows: list[dict[str, Any]]) -> int:
    """重复采集只更新内容，不动处理状态与草稿。comment_ts 为 0 表示平台没给时间，沿用首次看到的时间。"""
    now, now_ts, saved = db.now_iso(), int(time.time()), 0
    for r in rows:
        cid, text = str(r.get("comment_id") or "").strip(), str(r.get("text") or "").strip()
        if not cid or not text:
            continue
        author = str(r.get("author_name") or "用户").strip()
        bio = str(r.get("author_bio") or "").replace("\n", " ").strip()
        digg, ts = int(r.get("digg_count") or 0), int(r.get("comment_ts") or 0)
        cls = classify_comment(text)
        conn.execute(
            """INSERT INTO comment_leads(
                 platform, work_id, comment_id, work_title, author_name, author_bio, ip_label, lead_tier, text,
                 digg_count, reply_count, comment_ts, intent, intent_tag, intent_score, template_key, collected_at, updated_at
               ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(platform, work_id, comment_id) DO UPDATE SET
                 work_title=COALESCE(NULLIF(excluded.work_title,''), work_title), author_name=excluded.author_name,
                 author_bio=COALESCE(NULLIF(excluded.author_bio,''), author_bio),
                 ip_label=COALESCE(NULLIF(excluded.ip_label,''), ip_label), lead_tier=excluded.lead_tier,
                 text=excluded.text, digg_count=excluded.digg_count, reply_count=excluded.reply_count,
                 comment_ts=CASE WHEN ? > 0 THEN excluded.comment_ts ELSE comment_ts END,
                 intent=excluded.intent, intent_tag=excluded.intent_tag, intent_score=excluded.intent_score,
                 updated_at=excluded.updated_at""",
            (
                platform, str(r.get("work_id") or platform), cid, str(r.get("work_title") or "").strip(), author, bio,
                str(r.get("ip_label") or "").strip(), classify_boss_tier(author, bio, text, digg_count=digg)["tier"], text,
                digg, int(r.get("reply_count") or 0), ts or now_ts, cls["intent"], cls["tag"], cls["score"],
                cls["templateKey"], now, now, ts,
            ),
        )
        saved += 1
    return saved


@db.atomic
def upsert_dms(conn: sqlite3.Connection, platform: str, rows: list[dict[str, Any]]) -> int:
    now, now_ts, saved = db.now_iso(), int(time.time()), 0
    for r in rows:
        tid, mid = str(r.get("thread_id") or "").strip(), str(r.get("message_id") or "").strip()
        text = str(r.get("text") or "").strip()
        if not tid or not mid or not text:
            continue
        sender = str(r.get("sender_name") or "私信用户").strip()
        bio = str(r.get("sender_bio") or "").replace("\n", " ").strip()
        ts, cls = int(r.get("msg_ts") or 0), classify_dm(sender, bio, text)
        conn.execute(
            """INSERT INTO dm_messages(
                 platform, thread_id, message_id, sender_name, sender_handle, sender_bio, text, context_summary, msg_ts,
                 needs_reply, priority_tier, priority_reason, template_key, url, collected_at, updated_at
               ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(platform, thread_id, message_id) DO UPDATE SET
                 sender_name=excluded.sender_name,
                 sender_handle=COALESCE(NULLIF(excluded.sender_handle,''), sender_handle),
                 sender_bio=COALESCE(NULLIF(excluded.sender_bio,''), sender_bio),
                 context_summary=excluded.context_summary,
                 msg_ts=CASE WHEN ? > 0 THEN excluded.msg_ts ELSE msg_ts END,
                 needs_reply=excluded.needs_reply, priority_tier=excluded.priority_tier,
                 priority_reason=excluded.priority_reason, url=COALESCE(NULLIF(excluded.url,''), url),
                 updated_at=excluded.updated_at""",
            (
                platform, tid, mid, sender, str(r.get("sender_handle") or "").strip(), bio, text,
                str(r.get("context_summary") or "").strip(), ts or now_ts, int(cls["needsReply"]), cls["tier"],
                cls["reason"], cls["templateKey"], str(r.get("url") or "").strip(), now, now, ts,
            ),
        )
        saved += 1
    return saved


# ---------- 判断与统计 ----------

def needs_reply(kind: str, r: Any) -> bool:
    """收件箱与漏斗共用的唯一判断，保证两处数字一致。"""
    if kind == "dm":
        return bool(r["needs_reply"]) and not (r["replied_text"] or r["status"] in (*_DONE, "ignored"))
    return comment_needs_reply(
        status=r["status"], intent=r["intent"], intent_score=r["intent_score"], lead_tier=_tier(r), replied_text=r["replied_text"]
    )


def _tier(r: Any) -> str:
    """拆分前的旧评论可能没有分级，现算一次。"""
    return r["lead_tier"] or classify_boss_tier(r["author_name"], r["author_bio"], r["text"], digg_count=r["digg_count"])["tier"]


def is_replied(r: Any) -> bool:
    return bool(r["replied_text"]) or r["status"] in _DONE


def rows(conn: sqlite3.Connection, kind: str) -> list[sqlite3.Row]:
    ids = ",".join(f"'{p['id']}'" for p in PLATFORMS)
    return conn.execute(f"SELECT * FROM {_TABLES[kind][0]} WHERE platform IN ({ids})").fetchall()


def _priority(kind: str, r: Any) -> int:
    if kind == "dm":
        return {"S": 110, "A": 95}.get(r["priority_tier"], 75)
    boss = classify_boss_tier(r["author_name"], r["author_bio"], r["text"], digg_count=r["digg_count"])["bossScore"]
    return max(boss, int(r["intent_score"] or 0))


def _summary(conn: sqlite3.Connection, all_rows: list[tuple[str, sqlite3.Row, bool]]) -> dict[str, Any]:
    status = {r["platform"]: r for r in conn.execute("SELECT * FROM platform_status")}
    sync = {r["platform"]: r for r in conn.execute("SELECT * FROM platform_sync_state WHERE kind='ops'")}
    plats: dict[str, dict[str, Any]] = {}
    for spec in PLATFORMS:
        pid = spec["id"]
        ps, ss = status.get(pid), sync.get(pid)
        plats[pid] = {
            **{k: spec[k] for k in ("id", "name", "commentUrl", "dmUrl", "loginUrl")},
            "loginState": ps["state"] if ps else "unconnected",
            "loginDetail": ps["detail"] if ps else "尚未检查",
            "checkedAt": ps["checked_at"] if ps else "",
            "lastSyncAt": ss["last_success_at"] if ss else "",
            "lastSyncStatus": ss["status"] if ss else "never",
            "lastSyncError": ss["error_msg"] if ss else "",
            "needsReplyCount": 0, "needsReplyDms": 0, "needsReplyComments": 0,
            "totalAll": 0, "totalDms": 0, "totalComments": 0,
        }
    replied = 0
    for kind, r, need in all_rows:
        p, suffix = plats[r["platform"]], "Dms" if kind == "dm" else "Comments"
        p["totalAll"] += 1
        p[f"total{suffix}"] += 1
        replied += is_replied(r)
        if need:
            p["needsReplyCount"] += 1
            p[f"needsReply{suffix}"] += 1
    last = conn.execute("SELECT v FROM kv WHERE k='ops_hub_last_sync'").fetchone()
    total = lambda key: sum(p[key] for p in plats.values())  # noqa: E731
    return {
        "platforms": list(plats.values()),
        "summary": {
            "needsReplyTotal": total("needsReplyCount"),
            "needsReplyDms": total("needsReplyDms"),
            "needsReplyComments": total("needsReplyComments"),
            "totalAll": total("totalAll"),
            "repliedCount": replied,
            "lastSyncAt": last["v"] if last else "",
        },
    }


def _load(conn: sqlite3.Connection) -> list[tuple[str, sqlite3.Row, bool]]:
    return [(kind, r, needs_reply(kind, r)) for kind in _TABLES for r in rows(conn, kind)]


def counts(conn: sqlite3.Connection) -> dict[str, Any]:
    return _summary(conn, _load(conn))


def _item(kind: str, r: sqlite3.Row, need: bool, cfg: dict[str, Any]) -> dict[str, Any]:
    dm, pid = kind == "dm", r["platform"]
    spec = PLATFORM_MAP[pid]
    author, bio = (r["sender_name"], r["sender_bio"]) if dm else (r["author_name"], r["author_bio"])
    container, item = (r["thread_id"], r["message_id"]) if dm else (r["work_id"], r["comment_id"])
    reply = build_personalized_reply(
        author_name=author, author_bio=bio, text=r["text"], kind=kind,
        intent_tag="私信" if dm else r["intent_tag"], platform=pid,
        repo_keyword=str(cfg.get("repoKeyword") or "zinan92/park-studio"),
    )
    # 使用者改过的草稿原样保留；没改过的按当前规则重新生成。
    draft = r["draft_reply"] if r["draft_edited"] or not is_generic_boilerplate(r["draft_reply"]) else reply["text"]
    return {
        "uid": f"{kind}:{pid}:{container}:{item}",
        "kind": kind,
        "platform": pid,
        "platformName": spec["name"],
        "containerId": container,
        "itemId": item,
        "authorName": author or ("私信用户" if dm else "用户"),
        "authorBio": bio,
        "bioTag": extract_bio_tag(bio),
        "sourceTitle": (r["context_summary"] or "私信对话") if dm else (r["work_title"] or container),
        "text": r["text"],
        "ts": int((r["msg_ts"] if dm else r["comment_ts"]) or 0),
        "needsReply": need,
        "tier": (r["priority_tier"] or "C") if dm else _tier(r),
        "replyHint": reply["hint"],
        "status": r["status"],
        "draftReply": draft,
        "warnings": check_reply_compliance(draft)["warnings"],
        "repliedText": r["replied_text"],
        "repliedAt": r["replied_at"] or "",
        "openUrl": (r["url"] or spec["dmUrl"]) if dm else spec["commentUrl"],
    }


def build_hub(conn: sqlite3.Connection, cfg: dict[str, Any], *, limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
    """统计数字覆盖全部记录；items 每个平台各取最靠前的若干条（待回复与其余分别计数）。"""
    loaded = _load(conn)
    ts = lambda kind, r: int((r["msg_ts"] if kind == "dm" else r["comment_ts"]) or 0)  # noqa: E731
    pending = sorted(
        (x for x in loaded if x[2]), key=lambda x: (x[0] == "dm", _priority(x[0], x[1]), ts(x[0], x[1])), reverse=True
    )
    rest = sorted((x for x in loaded if not x[2]), key=lambda x: ts(x[0], x[1]), reverse=True)
    picked: list[tuple[str, sqlite3.Row, bool]] = []
    for group in (pending, rest):
        taken: dict[str, int] = {}
        for x in group:
            pid = x[1]["platform"]
            if taken.get(pid, 0) < limit:
                taken[pid] = taken.get(pid, 0) + 1
                picked.append(x)
    return {**_summary(conn, loaded), "limit": limit, "items": [_item(k, r, need, cfg) for k, r, need in picked]}


# ---------- 处理一条 ----------

def _where(kind: str) -> tuple[str, str]:
    table, container, item = _TABLES["dm" if kind == "dm" else "comment"]
    return table, f"platform=? AND {container}=? AND {item}=?"


def get_item(conn: sqlite3.Connection, cfg: dict[str, Any], key: tuple[str, str, str, str]) -> dict[str, Any]:
    kind = "dm" if key[0] == "dm" else "comment"
    table, where = _where(kind)
    r = conn.execute(f"SELECT * FROM {table} WHERE {where}", key[1:]).fetchone()
    if not r:
        raise db.NotFound("未找到这条互动，请刷新页面")
    return _item(kind, r, needs_reply(kind, r), cfg)


def _update(conn: sqlite3.Connection, key: tuple[str, str, str, str], **values: Any) -> None:
    table, where = _where(key[0])
    sets = ", ".join(f"{k}=?" for k in values)
    cur = conn.execute(f"UPDATE {table} SET {sets}, updated_at=? WHERE {where}", (*values.values(), db.now_iso(), *key[1:]))
    if not cur.rowcount:
        raise db.NotFound("未找到这条互动，请刷新页面")


@db.atomic
def save_draft(conn: sqlite3.Connection, key: tuple[str, str, str, str], text: str) -> list[str]:
    """保存草稿，返回合规提醒。清空草稿等于恢复系统建议。"""
    clean = text.strip()
    _update(conn, key, draft_reply=clean, draft_edited=int(bool(clean)))
    return check_reply_compliance(clean)["warnings"] if clean else []


@db.atomic
def mark_replied(conn: sqlite3.Connection, key: tuple[str, str, str, str], text: str) -> list[str]:
    """登记已经在平台上发出的回复。发都发了，所以只提醒、不拦截。"""
    clean = (text or "").strip()
    if not clean:
        raise ValueError("回复内容不能为空")
    table, where = _where(key[0])
    row = conn.execute(f"SELECT status FROM {table} WHERE {where}", key[1:]).fetchone()
    status = "converted" if row and row["status"] == "converted" else "replied"
    _update(conn, key, status=status, draft_reply=clean, replied_text=clean, replied_at=db.now_iso())
    name = PLATFORM_MAP.get(key[1], {}).get("name", key[1])
    db.log_event(conn, name, f"登记已回{'私信' if key[0] == 'dm' else '评论'}", clean[:40])
    return check_reply_compliance(clean)["warnings"]


@db.atomic
def set_status(conn: sqlite3.Connection, key: tuple[str, str, str, str], status: str) -> None:
    if status not in ("pending", "ignored"):
        raise ValueError(f"无效状态：{status}")
    _update(conn, key, status=status)


@db.atomic
def to_client(conn: sqlite3.Connection, key: tuple[str, str, str, str], amount: int = 0) -> int:
    """记为客户线索，并带上来源作品与评论编号，供 Park Studio 归因。"""
    kind, pid, container, item = key
    table, where = _where(kind)
    r = conn.execute(f"SELECT * FROM {table} WHERE {where}", key[1:]).fetchone()
    if not r:
        raise db.NotFound("未找到这条互动，请刷新页面")
    if r["client_id"] and conn.execute("SELECT 1 FROM clients WHERE id=?", (r["client_id"],)).fetchone():
        return int(r["client_id"])
    dm, name = kind == "dm", PLATFORM_MAP.get(pid, {}).get("name", pid)
    author = (r["sender_name"] if dm else r["author_name"]) or f"{name}用户"
    title = (r["context_summary"] if dm else r["work_title"]) or ""
    client_id = clients.create(
        conn, name=author, niche=f"{name}潜客", stage="新线索", amount=int(amount),
        source=f"{name}{'私信' if dm else '评论'} · {title[:24] or container}",
        next_step="引导进本地群 / 填需求问卷", note=f"原文：{r['text'][:120]}", platform=pid,
        work_id="" if dm or container in _PLACEHOLDER_WORKS else container,
        work_title="" if dm else title, comment_id="" if dm else item,
    )
    _update(conn, key, status="converted", client_id=client_id)
    db.log_event(conn, name, "记入客户线索", author)
    return client_id
