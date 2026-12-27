"""Park Studio OPS 核心引擎：4 平台只读采集 · 智能分流与合规建议回复 · 粉丝群与进群快照 · 每日日报/问卷节奏 · 线上问卷回流与微信变现漏斗。"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import sqlite3
import time
import urllib.request
from datetime import datetime, timedelta
from typing import Any

import httpx
import websockets

from . import cdp, config, daily, db

DOUYIN_CREATOR_COMMENT_URL = "https://creator.douyin.com/creator-micro/interactive/comment"

OPS_PLATFORMS: tuple[dict[str, str], ...] = (
    {
        "id": "xhs",
        "name": "小红书",
        "commentUrl": "https://www.xiaohongshu.com/notification",
        "dmUrl": "https://www.xiaohongshu.com/chat?channel_id=&channel_type=web_engagement_notification_page",
        "loginUrl": "https://www.xiaohongshu.com/explore",
    },
    {
        "id": "douyin",
        "name": "抖音",
        "commentUrl": DOUYIN_CREATOR_COMMENT_URL,
        "dmUrl": "https://creator.douyin.com/creator-micro/data/following/chat",
        "loginUrl": "https://creator.douyin.com/creator-micro/home",
    },
    {
        "id": "channels",
        "name": "视频号",
        "commentUrl": "https://channels.weixin.qq.com/platform/comment",
        "dmUrl": "https://channels.weixin.qq.com/platform/private_msg",
        "loginUrl": "https://channels.weixin.qq.com/platform",
    },
    {
        "id": "x",
        "name": "X",
        "commentUrl": "https://x.com/notifications/mentions",
        "dmUrl": "https://x.com/i/chat",
        "loginUrl": "https://x.com/home",
    },
)
OPS_PLATFORM_MAP: dict[str, dict[str, str]] = {p["id"]: p for p in OPS_PLATFORMS}

OPS_GROUP_PLATFORMS: dict[str, dict[str, str]] = {
    "douyin": {"id": "douyin", "name": "抖音群", "openUrl": "https://creator.douyin.com/creator-micro/data/following/chat"},
    "xhs": {"id": "xhs", "name": "小红书群", "openUrl": "https://www.xiaohongshu.com/chat?channel_id=&channel_type=web_engagement_notification_page"},
    "channels": {"id": "channels", "name": "视频号群", "openUrl": "https://channels.weixin.qq.com/platform/private_msg"},
    "wechat": {"id": "wechat", "name": "微信付费群", "openUrl": ""},
}

OPS_INTAKE_STAGES: tuple[dict[str, Any], ...] = (
    {"id": "new", "label": "新提交 · 待加微信", "paid": False, "defaultAmount": 0},
    {"id": "wechat_added", "label": "已加微信沟通", "paid": False, "defaultAmount": 0},
    {"id": "paid_199", "label": "已进 ¥199 实战群", "paid": True, "defaultAmount": 199},
    {"id": "consult_booked", "label": "已成交 1v1 诊断", "paid": True, "defaultAmount": 1000},
    {"id": "coaching_closed", "label": "已成交深度陪跑", "paid": True, "defaultAmount": 20000},
    {"id": "archived", "label": "暂不匹配 / 归档", "paid": False, "defaultAmount": 0},
)
OPS_INTAKE_STAGE_MAP: dict[str, dict[str, Any]] = {s["id"]: s for s in OPS_INTAKE_STAGES}

_LIST_KEYWORDS = (
    "清单", "列表", "文档", "链接", "地址", "地止", "github", "开源", "安装包", "发我", "求发",
    "怎么装", "怎么用", "教程", "资料", "工具", "脚本", "模板", "skill", "cli", "工作台",
    "求分享", "怎么下", "哪里下", "求链接", "求一份", "发一份", "ai日报", "日报",
    "爆款拆解", "提示词", "prompt", "三连", "一键三", "求截图", "领资料", "诊断", "进群", "加群",
)
_CONSULT_KEYWORDS = (
    "多少钱", "价格", "报价", "收费", "付费", "怎么买", "购买", "咨询", "陪跑", "1v1",
    "一对一", "报名", "课程", "会员", "服务", "怎么收费", "能教", "带带",
    "指导", "指点", "定价", "交付", "找你", "后端产品",
)
_COOP_KEYWORDS = (
    "合作", "商务", "联系", "对接", "定制", "代做", "企业", "外包", "约聊", "私聊", "私信你",
)
_PAIN_KEYWORDS = (
    "没赚到", "没有赚钱", "没变现", "不懂流量", "迷茫", "自嗨", "卡点", "挣扎", "焦虑",
    "本地部署", "封号", "封了", "禁言", "变现",
)
_QUESTION_HINTS = (
    "?", "？", "怎么", "如何", "为什么", "为啥", "能不能", "可以吗", "请问",
    "有没有", "区别", "封号", "风控", "卡住", "报错", "失败", "支持吗", "行不行", "是否可以",
)

_FORBIDDEN_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(微信|威信|微芯|绿泡泡|地球号|vx|v信|wechat|wx[:：\s]?[a-z0-9_-]{3,})", re.I), "含微信/站外引流词，平台极易限流或吞消息"),
    (re.compile(r"(加我|加v|加微|扣扣|qq\s*\d{5,}|公众号搜)", re.I), "含直接导流至站外指令"),
    (re.compile(r"(https?://|www\.|[a-z0-9-]+\.(com|cn|net|io|org)/)", re.I), "含外部 URL 链接，公域评论/私信容易被吞"),
    (re.compile(r"(1[3-9]\d{9})"), "含疑似手机号"),
    (re.compile(r"(二维码|扫码加|私下转账|支付宝转)"), "含站外交易/二维码导流词"),
]

_BOSS_S_PAT = re.compile(
    r"(创始人|联合创始人|CEO|董事长|总裁|总经理|合伙人|老板|主理人|企业主|厂长|投资人|天使投资|"
    r"外贸工厂|制造业|跨境电商|连锁|门店|品牌方|公司|机构|律所|诊所|地产|医疗|医美|装修|建材|供应链|MCN|团队\s*\d+)",
    re.I,
)
_BOSS_A_PAT = re.compile(
    r"(咨询|顾问|律师|医生|心理|财税|教练|讲师|培训|私董会|IP|个人品牌|一人公司|独立开发|SaaS|自由职业|工作室|创业者|高管|总监|VP)",
    re.I,
)
_PARTNER_B_PAT = re.compile(
    r"(AI|智能体|Agent|自动化|工作流|内容|流量|短视频|小红书|抖音|私域|增长|运营|矩阵|剪辑|编导|达人|博主|自媒体)",
    re.I,
)
_DEEP_SIGNAL_PAT = re.compile(
    r"(怎么收费|多少钱|咨询|陪跑|1v1|一对一|交付|后端产品|定价|合作|对接|定制|企业|团队|"
    r"没赚到|没有赚钱|没变现|不懂流量|卡点|怎么变现|教教|指导|指点|约聊|怎么找你)",
    re.I,
)
_CONTACT_PAT = re.compile(r"(合作|商务|vx|微信|v:|邮箱|@|联系|咨询)", re.I)

_DM_NOISE_PAT = re.compile(
    r"^(你好|您好|hi|hello|哈喽|在吗|谢谢|谢谢你|谢谢啦|感谢|感谢感谢|好的谢谢|好的感谢|收到谢谢|点赞|关注了|已关注|收到|好的|好哒|好滴|好的呢|嗯嗯|ok|👍+|🙏+|系统通知|官方消息|关注了你)$",
    re.I,
)
_DM_SPAM_PAT = re.compile(
    r"(代运营|买粉|刷量|兼职日结|招代理|互粉互赞|加群领福利|推广合作vx|小红薯个人运营|账号权重不高|帮你起号|开发商推出|折扣房源|大平层|单价只有|对方账号异常|已被限制登录|消息无法送达)",
    re.I,
)

_BOILERPLATE_MARKERS = (
    "马上发你",
    "我马上回你",
    "主页简介里啦",
    "把整理好的内容发你",
    "感谢三连，整理好的资料",
    "核心交付就两件事：帮你定出",
    "我的 1v1 咨询不是泛泛聊天",
    "完整清单和开源地址我放在主页简介",
    "卡点往往不在工具本身",
    "太真实了，花钱堆算力",
    "感谢留言，整理好的内容",
    "主页简介和置顶里有更完整的框架",
    "这个点很有意思，你现在实际落地",
)


def _today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _day_offset(days: int) -> str:
    return (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")


def _parse_iso_to_ts(raw: str) -> int:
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


def _window_bounds(window: str) -> tuple[int, int, str, str]:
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


def check_reply_compliance(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    warnings: list[str] = []
    if not raw:
        warnings.append("回复内容不能为空")
    for pat, reason in _FORBIDDEN_PATTERNS:
        if pat.search(raw):
            warnings.append(reason)
    if len(raw) > 200:
        warnings.append("字数超过 200 字，建议精简")
    return {"safe": len(warnings) == 0, "warnings": warnings}


def classify_comment(text: str) -> dict[str, Any]:
    low = (text or "").strip().lower()
    if not low:
        return {"intent": "general", "tag": "泛互动", "score": 10, "templateKey": "bio_guide"}
    if any(k in low for k in _CONSULT_KEYWORDS):
        return {"intent": "high_intent", "tag": "问价格/咨询", "score": 96, "templateKey": "dm_guide"}
    if any(k in low for k in _COOP_KEYWORDS):
        return {"intent": "high_intent", "tag": "求合作/对接", "score": 92, "templateKey": "dm_guide"}
    if any(k in low for k in _LIST_KEYWORDS):
        return {"intent": "high_intent", "tag": "求清单/教程", "score": 86, "templateKey": "dm_guide"}
    if any(k in low for k in _PAIN_KEYWORDS):
        return {"intent": "question", "tag": "痛点提问", "score": 78, "templateKey": "direct_answer"}
    if any(k in low for k in _QUESTION_HINTS):
        return {"intent": "question", "tag": "痛点提问", "score": 72, "templateKey": "direct_answer"}
    return {"intent": "general", "tag": "泛互动", "score": 20, "templateKey": "bio_guide"}


def classify_boss_tier(
    author_name: str,
    author_bio: str,
    text: str,
    *,
    digg_count: int = 0,
) -> dict[str, Any]:
    who_txt = f"{author_name} {author_bio}".strip()
    reasons: list[str] = []
    who_score = 0
    tier = "C"

    m_s = _BOSS_S_PAT.search(who_txt)
    m_a = _BOSS_A_PAT.search(who_txt)
    m_b = _PARTNER_B_PAT.search(who_txt)
    if m_s:
        tier = "S"
        who_score = 65
        reasons.append(f"真老板/决策者（{m_s.group(1)}）")
    elif m_a:
        tier = "A"
        who_score = 45
        reasons.append(f"高客单个体/专业IP（{m_a.group(1)}）")
    elif m_b:
        tier = "B"
        who_score = 30
        reasons.append(f"潜在中间人/AI同行（{m_b.group(1)}）")

    if _CONTACT_PAT.search(author_bio or ""):
        who_score += 10
        reasons.append("简介留商务方式")

    sig_score = 0
    m_deep = _DEEP_SIGNAL_PAT.search(text or "")
    if m_deep:
        sig_score += 25
        reasons.append(f"强信号（{m_deep.group(1)}）")
        if tier == "C":
            tier = "A"
    elif digg_count >= 3:
        sig_score += 12
        reasons.append(f"高赞评论({digg_count}赞)")
    elif len((text or "").strip()) >= 15:
        sig_score += 8

    return {
        "tier": tier,
        "bossScore": min(100, who_score + sig_score),
        "reason": " · ".join(reasons) if reasons else "普通口令/互动",
    }


def classify_dm(sender_name: str, sender_bio: str, text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    if not raw or _DM_SPAM_PAT.search(raw):
        return {
            "needsReply": False,
            "tier": "C",
            "score": 10,
            "reason": "低优/推广消息",
            "intentTag": "泛互动",
            "templateKey": "direct_answer",
        }
    tinfo = classify_boss_tier(sender_name, sender_bio, raw)
    cls = classify_comment(raw)
    is_noise = bool(_DM_NOISE_PAT.match(raw)) or len(raw) <= 2
    needs = (not is_noise) or (tinfo["tier"] in ("S", "A")) or (cls["intent"] == "high_intent")
    tier = tinfo["tier"]
    if needs and tier == "C":
        tier = "A" if cls["intent"] == "high_intent" else "B"
    reason_parts = [
        p
        for p in (
            tinfo["reason"] if tinfo["reason"] != "普通口令/互动" else "",
            cls["tag"] if cls["tag"] != "泛互动" else "",
        )
        if p
    ]
    reason = " · ".join(reason_parts) or ("直接私信提问" if needs else "简短寒暄")
    score = max(int(tinfo["bossScore"]), int(cls["score"]), 78 if needs else 20)
    return {
        "needsReply": bool(needs),
        "tier": tier,
        "score": min(100, score),
        "reason": reason,
        "intentTag": cls["tag"] if cls["tag"] != "泛互动" else "私信消息",
        "templateKey": cls.get("templateKey") or "direct_answer",
    }


def comment_needs_reply(
    *,
    status: str,
    intent: str,
    intent_score: int,
    lead_tier: str,
    replied_text: str = "",
) -> bool:
    if replied_text or status in ("replied", "converted", "ignored"):
        return False
    if lead_tier in ("S", "A"):
        return True
    if intent in ("high_intent", "question") or int(intent_score or 0) >= 65:
        return True
    return False


def _clean_display_name(raw_name: str) -> str:
    name = re.sub(r"^[@\s]+", "", str(raw_name or "")).strip()
    name = re.sub(r"[（(\[【][^）)\]】]*$", "", name).strip()
    if not name or name in ("抖音用户", "用户", "私信用户", "小红书用户", "用户已注销"):
        return ""
    if re.fullmatch(r"[\d_.-]{5,}", name) or re.match(r"^用户\d{4,}$", name):
        return ""
    return name[:16]


def _extract_bio_tag(bio: str) -> str:
    s = re.sub(r"\s+", " ", str(bio or "")).strip()
    if not s:
        return ""
    s = re.sub(r"(?:vx|微信|绿泡泡|地球号|商务合作|合作联系|邮箱)[^，。|/｜\n]{0,30}", "", s, flags=re.I)
    parts = [p.strip(" ·•|-｜—，。！!？?") for p in re.split(r"[|｜/。\n；;，,]+", s) if p.strip(" ·•|-｜—，。！!？?")]
    for p in parts:
        if 2 <= len(p) <= 18 and not re.fullmatch(r"[\d\W]+", p) and not re.fullmatch(r"@[A-Za-z0-9_.-]+", p):
            return p
    return ""


def _looks_english(text: str) -> bool:
    s = str(text or "").strip()
    if not s:
        return False
    zh = len(re.findall(r"[\u4e00-\u9fff]", s))
    en = len(re.findall(r"[A-Za-z]", s))
    return en >= 8 and zh == 0


def _parse_cn_rel_time(label: str, now_ts: int | None = None) -> int:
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


def build_personalized_reply(
    *,
    author_name: str,
    author_bio: str,
    text: str,
    kind: str = "comment",
    intent_tag: str = "",
    platform: str = "douyin",
    repo_keyword: str = "zinan92/park-studio",
) -> dict[str, str]:
    name = _clean_display_name(author_name)
    bio_tag = _extract_bio_tag(author_bio)
    raw = (text or "").strip()
    low = raw.lower()
    is_dm = kind == "dm"

    if _looks_english(raw) or (platform == "x" and _looks_english(f"{author_name} {raw}")):
        hi = f"Hi {name}, " if name else "Hi, "
        bg = f"saw you're working on {bio_tag} — " if bio_tag else ""
        if any(k in low for k in ("collab", "partner", "consult", "price", "hire", "work together")):
            return {
                "hint": "Acknowledge background + ask for goal",
                "text": f"{hi}{bg}happy to connect. Share a quick 2-line overview of what you're building and where you're stuck, and I'll reply with concrete next steps.",
            }
        return {
            "hint": "Direct answer + open follow-up",
            "text": f"{hi}{bg}thanks for reaching out! What's the main bottleneck you're trying to solve right now?",
        }

    hi = f"{name}你好，" if name else "你好，"
    bg = f"看你在做{bio_tag}，" if bio_tag else ""
    group_label = {"douyin": "抖音粉丝群", "xhs": "小红书粉丝群", "channels": "视频号粉丝群"}.get(platform, "粉丝群")
    dm_tail = "方便直接在这里发我两句话聊聊你现在的现状吗？" if is_dm else "方便点头像私信发我两句话说说你现在的方向吗？"
    repo_kw = (repo_keyword or "zinan92/park-studio").strip()

    if any(k in low for k in ("交付", "解答什么", "咨询", "陪跑", "1v1", "一对一", "多少钱", "报价", "收费", "定价")):
        if platform in ("douyin", "xhs"):
            return {
                "hint": f"讲清交付边界 + 导进{group_label}置顶问卷",
                "text": f"{hi}{bg}我的 1v1 咨询核心交付就两件事：帮你定出能收钱的后端产品结构，再拆出可执行的前端获客路径。点我头像进{group_label}，群公告里有 1 分钟需求表，填完我先看你背景再联系。",
            }
        return {
            "hint": "直答交付边界 + 邀说现状",
            "text": f"{hi}{bg}我的 1v1 咨询不是泛泛聊天，核心交付就两件事：帮你定出能收钱的后端产品结构，再拆出可执行的前端获客路径。{dm_tail}",
        }

    if any(k in low for k in ("合作", "对接", "定制", "企业", "团队", "商务", "约聊")) or intent_tag == "求合作/对接":
        return {
            "hint": "确认背景 + 邀说合作场景",
            "text": f"{hi}{bg}很欢迎交流，{dm_tail.replace('方向', '合作场景和目标')}",
        }

    if any(k in low for k in ("工作台", "开源", "github", "park studio", "进群", "加群", "三群")):
        if platform in ("douyin", "xhs"):
            if is_dm:
                return {
                    "hint": f"给开源名 + 导进{group_label} + 问场景",
                    "text": f"{hi}{bg}开源工作台在 GitHub 搜 {repo_kw}，上手指南和每天 AI 日报我都放在主页{group_label}公告里了，点我头像就能进。顺便问下，你主要是自己做自媒体，还是给现有业务提效？",
                }
            return {
                "hint": f"站内导进{group_label}（零风控）",
                "text": f"{hi}{bg}工作台开源地址、上手指南和每天的 AI 日报都在我主页{group_label}公告里，直接点头像进群就能领，卡在哪一步群里说～",
            }
        return {
            "hint": "发开源工作台 + 顺手问场景",
            "text": f"{hi}{bg}开源工作台在 GitHub 搜 {repo_kw} 就能用；顺便问下你现在是自己在做内容，还是想用 AI 搭产品变现？",
        }

    if any(k in low for k in _LIST_KEYWORDS) or intent_tag == "求清单/教程":
        if platform in ("douyin", "xhs"):
            if is_dm:
                return {
                    "hint": f"导进{group_label}领资料 + 问场景",
                    "text": f"{hi}{bg}整理好的资料和每天 AI 日报我都放在主页{group_label}公告里了，点我头像就能进；顺便问下你现在是自己做内容，还是想给现有业务搭获客/提效？",
                }
            return {
                "hint": f"站内导进{group_label}（零风控）",
                "text": f"{hi}{bg}整理好的清单和说明我都放在主页{group_label}公告里了，直接点头像进群就能领，顺便也可以说说你现在卡在哪一步。",
            }
        return {
            "hint": "兑现资料 + 顺手问场景",
            "text": f"{hi}{bg}整理好的资料和步骤我这就发你；顺便问下你现在是自己做内容，还是想用 AI 搭产品变现？",
        }

    if any(k in low for k in _PAIN_KEYWORDS) or any(k in low for k in _QUESTION_HINTS) or intent_tag == "痛点提问":
        return {
            "hint": "先给判断 + 反问 1 句卡点",
            "text": f"{hi}{bg}这个问题挺关键，多数人卡住往往不是工具不够，而是没先锁死谁愿意为结果付钱。你现在主要卡在流量，还是不知道卖什么？",
        }

    if is_dm:
        return {
            "hint": "友好承接 + 聚焦需求",
            "text": f"{hi}{bg}收到消息了，方便简单说下你最想解决的具体问题吗？我针对性回你。",
        }
    return {
        "hint": "轻量互动 + 留对话口",
        "text": f"{hi}{bg}感谢留言，你平时落地这一块最常卡在哪个环节？",
    }


def _is_generic_boilerplate(draft: str) -> bool:
    s = (draft or "").strip()
    if not s:
        return True
    return any(m in s for m in _BOILERPLATE_MARKERS)


# ==================== 评论与私信落库 & 聚合收件箱 ====================

def upsert_platform_comments(conn: sqlite3.Connection, platform: str, rows: list[dict[str, Any]]) -> dict[str, int]:
    pid = (platform or "douyin").strip().lower()
    now_iso = db.now_iso()
    saved = 0
    for item in rows:
        wid = str(item.get("work_id") or item.get("workId") or pid).strip() or pid
        cid = str(item.get("comment_id") or item.get("commentId") or "").strip()
        text = str(item.get("text") or "").strip()
        if not cid or not text:
            continue
        wtitle = str(item.get("work_title") or item.get("workTitle") or "").strip()
        author = str(item.get("author_name") or item.get("authorName") or "用户").strip()
        bio = str(item.get("author_bio") or item.get("authorBio") or "").replace("\n", " ").strip()
        ip_lbl = str(item.get("ip_label") or item.get("ipLabel") or "").strip()
        digg = int(item.get("digg_count") or item.get("diggCount") or 0)
        rcnt = int(item.get("reply_count") or item.get("replyCount") or 0)
        ts = int(item.get("comment_ts") or item.get("commentTs") or 0)

        cls = classify_comment(text)
        tinfo = classify_boss_tier(author, bio, text, digg_count=digg)
        tkey = str(cls.get("templateKey") or "dm_guide")

        ex = conn.execute(
            "SELECT status FROM comment_leads WHERE platform=? AND work_id=? AND comment_id=?",
            (pid, wid, cid),
        ).fetchone()
        if ex:
            conn.execute(
                """UPDATE comment_leads
                   SET work_title=CASE WHEN ?!='' THEN ? ELSE work_title END,
                       author_name=?, author_bio=CASE WHEN ?!='' THEN ? ELSE author_bio END,
                       ip_label=CASE WHEN ?!='' THEN ? ELSE ip_label END,
                       lead_tier=?, text=?, digg_count=?, reply_count=?, comment_ts=?,
                       intent=?, intent_tag=?, intent_score=?, updated_at=?
                   WHERE platform=? AND work_id=? AND comment_id=?""",
                (wtitle, wtitle, author, bio, bio, ip_lbl, ip_lbl, tinfo["tier"], text, digg, rcnt, ts, cls["intent"], cls["tag"], cls["score"], now_iso, pid, wid, cid),
            )
        else:
            conn.execute(
                """INSERT INTO comment_leads(
                     platform, work_id, comment_id, work_title, author_name, author_bio, ip_label, lead_tier,
                     text, digg_count, reply_count, comment_ts, intent, intent_tag, intent_score,
                     status, draft_reply, template_key, replied_text, replied_at, client_id, collected_at, updated_at
                   ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'pending', '', ?, '', NULL, NULL, ?, ?)""",
                (pid, wid, cid, wtitle, author, bio, ip_lbl, tinfo["tier"], text, digg, rcnt, ts, cls["intent"], cls["tag"], cls["score"], tkey, now_iso, now_iso),
            )
        saved += 1
    conn.commit()
    return {"saved": saved}


def upsert_dm_messages(conn: sqlite3.Connection, platform: str, rows: list[dict[str, Any]]) -> dict[str, int]:
    pid = (platform or "douyin").strip().lower()
    now_iso = db.now_iso()
    saved = 0
    for item in rows:
        tid = str(item.get("thread_id") or item.get("threadId") or "").strip()
        mid = str(item.get("message_id") or item.get("messageId") or "").strip()
        text = str(item.get("text") or "").strip()
        if not tid or not mid or not text:
            continue
        sender = str(item.get("sender_name") or item.get("senderName") or "私信用户").strip()
        handle = str(item.get("sender_handle") or item.get("senderHandle") or "").strip()
        bio = str(item.get("sender_bio") or item.get("senderBio") or "").replace("\n", " ").strip()
        ctx = str(item.get("context_summary") or item.get("contextSummary") or "").strip()
        ts = int(item.get("msg_ts") or item.get("msgTs") or 0)
        url = str(item.get("url") or "").strip()

        dm_cls = classify_dm(sender, bio, text)
        ex = conn.execute(
            "SELECT status FROM dm_messages WHERE platform=? AND thread_id=? AND message_id=?",
            (pid, tid, mid),
        ).fetchone()
        if ex:
            conn.execute(
                """UPDATE dm_messages
                   SET sender_name=?, sender_handle=CASE WHEN ?!='' THEN ? ELSE sender_handle END,
                       sender_bio=CASE WHEN ?!='' THEN ? ELSE sender_bio END,
                       text=?, context_summary=?, msg_ts=?, needs_reply=?, priority_tier=?, priority_reason=?,
                       url=CASE WHEN ?!='' THEN ? ELSE url END, updated_at=?
                   WHERE platform=? AND thread_id=? AND message_id=?""",
                (
                    sender, handle, handle, bio, bio, text, ctx, ts,
                    1 if dm_cls["needsReply"] else 0, dm_cls["tier"], dm_cls["reason"],
                    url, url, now_iso, pid, tid, mid,
                ),
            )
        else:
            conn.execute(
                """INSERT INTO dm_messages(
                     platform, thread_id, message_id, sender_name, sender_handle, sender_bio,
                     text, context_summary, msg_ts, needs_reply, priority_tier, priority_reason,
                     status, draft_reply, template_key, replied_text, replied_at, client_id, url, collected_at, updated_at
                   ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?, 'pending', '', ?, '', NULL, NULL, ?, ?, ?)""",
                (
                    pid, tid, mid, sender, handle, bio, text, ctx, ts,
                    1 if dm_cls["needsReply"] else 0, dm_cls["tier"], dm_cls["reason"],
                    dm_cls["templateKey"], url, now_iso, now_iso,
                ),
            )
        saved += 1
    conn.commit()
    return {"saved": saved}


def build_ops_hub(conn: sqlite3.Connection, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    c = cfg or config.load_config()
    repo_kw = str(c.get("repoKeyword") or "zinan92/park-studio")
    plat_status_rows = {
        str(r["platform"]): dict(r)
        for r in conn.execute("SELECT platform, state, detail, checked_at FROM platform_status").fetchall()
    }
    sync_rows = {
        str(r["platform"]): dict(r)
        for r in conn.execute("SELECT platform, status, count, error_msg, last_success_at FROM platform_sync_state WHERE kind='ops'").fetchall()
    }

    plat_buckets: dict[str, dict[str, Any]] = {}
    for spec in OPS_PLATFORMS:
        pid = spec["id"]
        ps = plat_status_rows.get(pid) or {}
        ss = sync_rows.get(pid) or {}
        plat_buckets[pid] = {
            "id": pid,
            "name": spec["name"],
            "commentUrl": spec["commentUrl"],
            "dmUrl": spec["dmUrl"],
            "loginUrl": spec["loginUrl"],
            "loginState": str(ps.get("state") or "unconnected"),
            "loginDetail": str(ps.get("detail") or "尚未检查"),
            "checkedAt": str(ps.get("checked_at") or ""),
            "lastSyncAt": str(ss.get("last_success_at") or ""),
            "lastSyncStatus": str(ss.get("status") or "never"),
            "lastSyncError": str(ss.get("error_msg") or ""),
            "needsReplyCount": 0,
            "needsReplyDms": 0,
            "needsReplyComments": 0,
            "totalAll": 0,
            "totalDms": 0,
            "totalComments": 0,
        }

    items: list[dict[str, Any]] = []
    replied_cnt = 0

    for r in [dict(x) for x in conn.execute("SELECT * FROM dm_messages WHERE platform IN ('xhs','douyin','channels','x') ORDER BY msg_ts DESC, updated_at DESC LIMIT 300").fetchall()]:
        pid = str(r["platform"])
        if pid not in plat_buckets:
            continue
        pb = plat_buckets[pid]
        pb["totalAll"] += 1
        pb["totalDms"] += 1
        status = str(r["status"] or "pending")
        replied_text = str(r["replied_text"] or "")
        is_done = bool(replied_text or status in ("replied", "converted", "ignored"))
        if replied_text or status in ("replied", "converted"):
            replied_cnt += 1
        needs = bool(int(r["needs_reply"] or 0)) and not is_done
        if needs:
            pb["needsReplyCount"] += 1
            pb["needsReplyDms"] += 1
        tier = str(r["priority_tier"] or ("A" if needs else "C"))
        raw_draft = str(r["draft_reply"] or "")
        pers = build_personalized_reply(
            author_name=str(r["sender_name"] or ""),
            author_bio=str(r["sender_bio"] or ""),
            text=str(r["text"] or ""),
            kind="dm",
            intent_tag="私信",
            platform=pid,
            repo_keyword=repo_kw,
        )
        draft = pers["text"] if _is_generic_boilerplate(raw_draft) else raw_draft
        items.append({
            "uid": f"dm:{pid}:{r['thread_id']}:{r['message_id']}",
            "kind": "dm",
            "platform": pid,
            "platformName": pb["name"],
            "containerId": str(r["thread_id"]),
            "itemId": str(r["message_id"]),
            "authorName": str(r["sender_name"] or "私信用户"),
            "authorBio": str(r["sender_bio"] or ""),
            "bioTag": _extract_bio_tag(str(r["sender_bio"] or "")),
            "sourceTitle": str(r["context_summary"] or "私信对话"),
            "text": str(r["text"] or ""),
            "ts": int(r["msg_ts"] or 0),
            "needsReply": needs,
            "tier": tier,
            "priorityScore": (100 if tier == "S" else (85 if tier == "A" else (65 if needs else 20))) + 10,
            "replyHint": pers["hint"],
            "status": status,
            "draftReply": draft,
            "repliedText": replied_text,
            "repliedAt": str(r["replied_at"] or ""),
            "openUrl": str(r["url"] or pb["dmUrl"]),
            "compliance": check_reply_compliance(draft),
        })

    for r in [dict(x) for x in conn.execute("SELECT * FROM comment_leads WHERE platform IN ('xhs','douyin','channels','x') ORDER BY comment_ts DESC, updated_at DESC LIMIT 400").fetchall()]:
        pid = str(r["platform"] or "douyin")
        if pid not in plat_buckets:
            continue
        pb = plat_buckets[pid]
        pb["totalAll"] += 1
        pb["totalComments"] += 1
        status = str(r["status"] or "pending")
        replied_text = str(r["replied_text"] or "")
        if replied_text or status in ("replied", "converted"):
            replied_cnt += 1
        author_bio = str(r.get("author_bio") or "")
        tinfo = classify_boss_tier(str(r.get("author_name") or ""), author_bio, str(r.get("text") or ""), digg_count=int(r.get("digg_count") or 0))
        tier = str(r.get("lead_tier") or "") or tinfo["tier"]
        needs = comment_needs_reply(
            status=status,
            intent=str(r.get("intent") or "general"),
            intent_score=int(r.get("intent_score") or 0),
            lead_tier=tier,
            replied_text=replied_text,
        )
        if needs:
            pb["needsReplyCount"] += 1
            pb["needsReplyComments"] += 1
        raw_draft = str(r.get("draft_reply") or "")
        pers = build_personalized_reply(
            author_name=str(r.get("author_name") or ""),
            author_bio=author_bio,
            text=str(r.get("text") or ""),
            kind="comment",
            intent_tag=str(r.get("intent_tag") or ""),
            platform=pid,
            repo_keyword=repo_kw,
        )
        draft = pers["text"] if _is_generic_boilerplate(raw_draft) else raw_draft
        items.append({
            "uid": f"comment:{pid}:{r['work_id']}:{r['comment_id']}",
            "kind": "comment",
            "platform": pid,
            "platformName": pb["name"],
            "containerId": str(r["work_id"]),
            "itemId": str(r["comment_id"]),
            "authorName": str(r.get("author_name") or "用户"),
            "authorBio": author_bio,
            "bioTag": _extract_bio_tag(author_bio),
            "sourceTitle": str(r.get("work_title") or r["work_id"] or ""),
            "text": str(r.get("text") or ""),
            "ts": int(r.get("comment_ts") or 0),
            "needsReply": needs,
            "tier": tier,
            "priorityScore": max(int(tinfo["bossScore"]), int(r.get("intent_score") or 0)),
            "replyHint": pers["hint"],
            "status": status,
            "draftReply": draft,
            "repliedText": replied_text,
            "repliedAt": str(r.get("replied_at") or ""),
            "openUrl": pb["commentUrl"],
            "compliance": check_reply_compliance(draft),
        })

    items.sort(
        key=lambda x: (
            1 if x["needsReply"] else 0,
            1 if x["status"] == "pending" else 0,
            1 if x["kind"] == "dm" else 0,
            int(x["priorityScore"]),
            int(x["ts"]),
        ),
        reverse=True,
    )
    needs_total = sum(p["needsReplyCount"] for p in plat_buckets.values())
    needs_dms = sum(p["needsReplyDms"] for p in plat_buckets.values())
    needs_comments = sum(p["needsReplyComments"] for p in plat_buckets.values())
    total_all = sum(p["totalAll"] for p in plat_buckets.values())
    last_sync_row = conn.execute("SELECT v FROM kv WHERE k='ops_hub_last_sync'").fetchone()

    return {
        "platforms": [plat_buckets[p["id"]] for p in OPS_PLATFORMS],
        "summary": {
            "needsReplyTotal": needs_total,
            "needsReplyDms": needs_dms,
            "needsReplyComments": needs_comments,
            "totalAll": total_all,
            "repliedCount": replied_cnt,
            "lastSyncAt": str(last_sync_row["v"]) if last_sync_row else "",
        },
        "items": items,
    }


def mark_ops_item_replied(
    conn: sqlite3.Connection,
    *,
    kind: str,
    platform: str,
    container_id: str,
    item_id: str,
    text: str,
    template_key: str = "custom",
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    clean = (text or "").strip()
    if not clean:
        raise ValueError("回复内容不能为空")
    comp = check_reply_compliance(clean)
    if not comp["safe"]:
        raise ValueError(f"合规拦截：{'；'.join(comp['warnings'])}")
    now_iso = db.now_iso()
    pid = (platform or "douyin").strip().lower()
    table, c_col, i_col = ("dm_messages", "thread_id", "message_id") if kind == "dm" else ("comment_leads", "work_id", "comment_id")
    conn.execute(
        f"""UPDATE {table}
           SET status=CASE WHEN status='converted' THEN 'converted' ELSE 'replied' END,
               draft_reply=?, template_key=?, replied_text=?, replied_at=?, updated_at=?
           WHERE platform=? AND {c_col}=? AND {i_col}=?""",
        (clean, template_key or "custom", clean, now_iso, now_iso, pid, str(container_id), str(item_id)),
    )
    pname = (OPS_PLATFORM_MAP.get(pid) or {}).get("name") or pid
    db.log_event(conn, pname, f"登记已回{'私信' if kind == 'dm' else '评论'}", clean[:40])
    conn.commit()
    return {"ok": True, "hub": build_ops_hub(conn, cfg)}


def update_ops_item_status(
    conn: sqlite3.Connection,
    *,
    kind: str,
    platform: str,
    container_id: str,
    item_id: str,
    status: str = "",
    draft_reply: str | None = None,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    now_iso = db.now_iso()
    pid = (platform or "douyin").strip().lower()
    table, c_col, i_col = ("dm_messages", "thread_id", "message_id") if kind == "dm" else ("comment_leads", "work_id", "comment_id")
    if status in ("pending", "replied", "ignored", "converted"):
        conn.execute(
            f"UPDATE {table} SET status=?, updated_at=? WHERE platform=? AND {c_col}=? AND {i_col}=?",
            (status, now_iso, pid, str(container_id), str(item_id)),
        )
    if isinstance(draft_reply, str):
        conn.execute(
            f"UPDATE {table} SET draft_reply=?, updated_at=? WHERE platform=? AND {c_col}=? AND {i_col}=?",
            (draft_reply, now_iso, pid, str(container_id), str(item_id)),
        )
    conn.commit()
    return {"ok": True, "hub": build_ops_hub(conn, cfg)}


def convert_ops_item_to_client(
    conn: sqlite3.Connection,
    *,
    kind: str,
    platform: str,
    container_id: str,
    item_id: str,
    amount: int = 0,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    pid = (platform or "douyin").strip().lower()
    pname = (OPS_PLATFORM_MAP.get(pid) or {}).get("name") or pid
    table, c_col, i_col = ("dm_messages", "thread_id", "message_id") if kind == "dm" else ("comment_leads", "work_id", "comment_id")
    row = conn.execute(f"SELECT * FROM {table} WHERE platform=? AND {c_col}=? AND {i_col}=?", (pid, str(container_id), str(item_id))).fetchone()
    if not row:
        raise KeyError("未找到对应互动记录")
    if row["client_id"]:
        ex = conn.execute("SELECT * FROM clients WHERE id=?", (row["client_id"],)).fetchone()
        if ex:
            return {"ok": True, "alreadyExists": True, "client": dict(ex), "hub": build_ops_hub(conn, cfg)}
    now_iso = db.now_iso()
    author = str(row["sender_name"] if kind == "dm" else row["author_name"]) or f"{pname}用户"
    title_ref = str(row["context_summary"] if kind == "dm" else row["work_title"])[:24] or str(container_id)
    source = f"{pname}{'私信' if kind == 'dm' else '评论'} · {title_ref}"
    note = f"原文：{str(row['text'])[:120]}"
    cur = conn.execute(
        "INSERT INTO clients(name, niche, stage, amount, source, next_step, note, created_at) VALUES (?,?,?,?,?,?,?,?)",
        (author, f"{pname}潜客", "新线索", int(amount), source, "引导进本地群 / 填需求问卷", note, now_iso),
    )
    cid = int(cur.lastrowid)
    conn.execute(
        f"UPDATE {table} SET status='converted', client_id=?, updated_at=? WHERE platform=? AND {c_col}=? AND {i_col}=?",
        (cid, now_iso, pid, str(container_id), str(item_id)),
    )
    db.log_event(conn, pname, "记入客户线索", author)
    conn.commit()
    return {"ok": True, "client": dict(conn.execute("SELECT * FROM clients WHERE id=?", (cid,)).fetchone()), "hub": build_ops_hub(conn, cfg)}


# ==================== 4 平台只读 CDP 采集器 ====================

async def _scan_tab_cdp(
    cfg: dict[str, Any],
    *,
    url: str,
    login_hints: tuple[str, ...],
    js_extract: str,
    wait_s: float = 4.5,
    api_url_hints: tuple[str, ...] = (),
    bring_to_front: bool = True,
) -> dict[str, Any]:
    st = cdp.chrome_status(cfg)
    if not st.get("online"):
        st = cdp.ensure_chrome(cfg, foreground=False)
    port = int(st.get("port") or 9333)
    tid, ws_url = cdp.create_blank_tab(port)
    msg_id = 0
    futures: dict[int, asyncio.Future[Any]] = {}
    api_bodies: list[dict[str, Any]] = []
    pending_net: dict[str, str] = {}

    try:
        async with websockets.connect(ws_url, max_size=32 * 1024 * 1024) as ws:
            async def send(method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
                nonlocal msg_id
                msg_id += 1
                i = msg_id
                fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
                futures[i] = fut
                await ws.send(json.dumps({"id": i, "method": method, "params": params or {}}))
                return await asyncio.wait_for(fut, timeout=20.0)

            async def fetch_body(rid: str, rurl: str) -> None:
                try:
                    res = await send("Network.getResponseBody", {"requestId": rid})
                    b = res.get("body", "")
                    if b and b.strip().startswith("{"):
                        api_bodies.append({"url": rurl, "data": json.loads(b)})
                except Exception:
                    pass

            async def reader() -> None:
                async for raw in ws:
                    msg = json.loads(raw)
                    if "id" in msg:
                        fut = futures.pop(msg["id"], None)
                        if fut and not fut.done():
                            if "error" in msg:
                                fut.set_exception(RuntimeError(str(msg["error"])))
                            else:
                                fut.set_result(msg.get("result", {}))
                    elif api_url_hints:
                        m = msg.get("method", "")
                        p = msg.get("params", {})
                        if m == "Network.responseReceived":
                            u = str((p.get("response") or {}).get("url") or "")
                            if any(h in u.lower() for h in api_url_hints):
                                pending_net[p["requestId"]] = u
                        elif m == "Network.loadingFinished":
                            rid = p.get("requestId")
                            if rid in pending_net:
                                asyncio.create_task(fetch_body(rid, pending_net.pop(rid)))

            rt = asyncio.create_task(reader())
            await send("Page.enable")
            await send("Runtime.enable")
            if api_url_hints:
                await send("Network.enable")
            if bring_to_front:
                try:
                    await send("Page.bringToFront")
                except Exception:
                    pass
            await send("Page.navigate", {"url": url})
            await asyncio.sleep(wait_s)
            if api_url_hints:
                await asyncio.sleep(0.8)

            async def ev(expr: str) -> Any:
                r = await send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
                return (r.get("result") or {}).get("value")

            href = str(await ev("location.href") or "").lower()
            body_head = str(await ev("(document.body && document.body.innerText || '').slice(0, 900)") or "")
            if any(h in href for h in login_hints):
                rt.cancel()
                return {"ok": False, "authExpired": True, "blockedCaptcha": False, "items": [], "apiBodies": api_bodies}
            if re.search(r"请完成下列验证|安全验证|滑动拼图|captcha", body_head, re.I):
                rt.cancel()
                return {"ok": False, "authExpired": False, "blockedCaptcha": True, "items": [], "apiBodies": api_bodies}
            rows = await ev(js_extract) if js_extract else []
            rt.cancel()
            return {"ok": True, "authExpired": False, "blockedCaptcha": False, "items": rows if isinstance(rows, list) else [], "apiBodies": api_bodies}
    finally:
        cdp.close_tab(port, tid)


async def scan_douyin_comments_cdp(conn: sqlite3.Connection, cfg: dict[str, Any], *, max_scrolls: int = 24) -> dict[str, Any]:
    st = cdp.chrome_status(cfg)
    if not st.get("online"):
        st = cdp.ensure_chrome(cfg, foreground=False)
    port = int(st.get("port") or 9333)
    tid, ws_url = cdp.create_blank_tab(port)
    comments_by_id: dict[str, dict[str, Any]] = {}
    pending_bodies: dict[str, str] = {}
    blocked_captcha = False
    auth_expired = False
    msg_id = 0
    futures: dict[int, asyncio.Future[Any]] = {}

    try:
        async with websockets.connect(ws_url, max_size=32 * 1024 * 1024) as ws:
            async def send(m: str, p: dict[str, Any] | None = None) -> dict[str, Any]:
                nonlocal msg_id
                msg_id += 1
                i = msg_id
                fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
                futures[i] = fut
                await ws.send(json.dumps({"id": i, "method": m, "params": p or {}}))
                return await asyncio.wait_for(fut, timeout=20.0)

            async def fetch_body(rid: str) -> None:
                try:
                    res = await send("Network.getResponseBody", {"requestId": rid})
                    b = res.get("body", "")
                    if not b or not b.strip().startswith("{"):
                        return
                    data = json.loads(b)
                    found: list[Any] = []
                    for k in ("comment_info_list", "comments", "comment_list"):
                        if isinstance(data.get(k), list):
                            found.extend(data[k])
                    if isinstance(data.get("data"), dict):
                        for k in ("comment_info_list", "comments", "comment_list"):
                            if isinstance(data["data"].get(k), list):
                                found.extend(data["data"][k])
                    for c in found:
                        if isinstance(c, dict):
                            cid = str(c.get("cid") or c.get("comment_id") or c.get("id") or "")
                            if cid:
                                comments_by_id[cid] = c
                except Exception:
                    pass

            async def reader() -> None:
                async for raw in ws:
                    msg = json.loads(raw)
                    if "id" in msg:
                        f = futures.pop(msg["id"], None)
                        if f and not f.done():
                            if "error" in msg:
                                f.set_exception(RuntimeError(str(msg["error"])))
                            else:
                                f.set_result(msg.get("result", {}))
                    else:
                        m = msg.get("method", "")
                        p = msg.get("params", {})
                        if m == "Network.responseReceived":
                            u = str((p.get("response") or {}).get("url") or "")
                            if "comment/list" in u.lower():
                                pending_bodies[p["requestId"]] = u
                        elif m == "Network.loadingFinished":
                            rid = p.get("requestId")
                            if rid in pending_bodies:
                                pending_bodies.pop(rid, None)
                                asyncio.create_task(fetch_body(rid))

            rt = asyncio.create_task(reader())
            await send("Page.enable")
            await send("Network.enable")
            await send("Runtime.enable")

            async def ev(expr: str) -> Any:
                r = await send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
                return (r.get("result") or {}).get("value")

            await send("Page.navigate", {"url": DOUYIN_CREATOR_COMMENT_URL})
            for _ in range(15):
                await asyncio.sleep(1.0)
                href = str(await ev("location.href") or "").lower()
                if "login" in href or "passport" in href:
                    auth_expired = True
                    break
                txt = str(await ev("document.body ? document.body.innerText.slice(0, 600) : ''") or "")
                if txt and ("选择作品" in txt or "评论管理" in txt) and "加载中" not in txt:
                    break

            if not auth_expired:
                await asyncio.sleep(1.5)
                await ev("""(() => {
                  const el = [...document.querySelectorAll('button, span, div')].find(e => (e.innerText||'').trim() === '选择作品');
                  if (el) el.click();
                })()""")
                await asyncio.sleep(2.0)
                await ev("""(() => {
                  const target = document.querySelector('.creator-unified-work, [class*="work-item"]');
                  if (target) target.click();
                })()""")
                await asyncio.sleep(2.5)

                stale = 0
                last_cnt = len(comments_by_id)
                for _ in range(max(1, min(max_scrolls, 36))):
                    if await ev("Boolean(document.querySelector('#captcha_container, .captcha_verify_container') || /请完成下列验证|安全验证/.test(document.body.innerText || ''))"):
                        blocked_captcha = True
                        break
                    await ev("""(() => {
                      window.scrollTo(0, document.body.scrollHeight);
                      for (const el of document.querySelectorAll('div, main, section')) {
                        if (el.scrollHeight > el.clientHeight + 100 && el.clientHeight > 200) el.scrollTop = el.scrollHeight;
                      }
                    })()""")
                    await asyncio.sleep(1.1)
                    cur = len(comments_by_id)
                    if cur > last_cnt:
                        last_cnt = cur
                        stale = 0
                    else:
                        stale += 1
                        if stale >= 3:
                            break
            rt.cancel()
    finally:
        cdp.close_tab(port, tid)

    norm = []
    for c in comments_by_id.values():
        cid = str(c.get("cid") or c.get("comment_id") or "")
        if not cid:
            continue
        user = c.get("user") or {}
        norm.append({
            "work_id": str(c.get("aweme_id") or "douyin_latest"),
            "comment_id": cid,
            "work_title": str(c.get("item_title") or "抖音作品"),
            "author_name": str(user.get("nickname") or "抖音用户").strip(),
            "author_bio": str(user.get("signature") or "").replace("\n", " ").strip(),
            "ip_label": str(c.get("ip_label") or "").strip(),
            "text": str(c.get("text") or "").strip(),
            "digg_count": int(c.get("digg_count") or 0),
            "reply_count": int(c.get("reply_comment_total") or c.get("reply_count") or 0),
            "comment_ts": int(c.get("create_time") or time.time()),
        })
    saved = upsert_platform_comments(conn, "douyin", norm)["saved"] if norm else 0
    return {"scanned": saved, "authExpired": auth_expired, "blockedCaptcha": blocked_captcha}


async def scan_ops_platform_cdp(conn: sqlite3.Connection, platform: str, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    pid = (platform or "").strip().lower()
    if pid not in OPS_PLATFORM_MAP:
        raise ValueError(f"不支持的平台：{pid}")
    c = cfg or config.load_config()
    spec = OPS_PLATFORM_MAP[pid]
    comments_saved = 0
    dms_saved = 0
    auth_expired = False
    blocked_captcha = False
    errors: list[str] = []

    if pid == "douyin":
        try:
            r_cm = await scan_douyin_comments_cdp(conn, c, max_scrolls=18)
            comments_saved += int(r_cm.get("scanned") or 0)
            auth_expired = bool(r_cm.get("authExpired"))
            blocked_captcha = bool(r_cm.get("blockedCaptcha"))
        except Exception as exc:
            errors.append(f"抖音评论: {exc}")

        if not auth_expired and not blocked_captcha:
            dm_js = """(() => {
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
            try:
                r_dm = await _scan_tab_cdp(c, url=spec["dmUrl"], login_hints=("login", "passport"), js_extract=dm_js, wait_s=5.5)
                if r_dm.get("authExpired"):
                    auth_expired = True
                elif r_dm.get("items"):
                    now_ts = int(time.time())
                    norm_dm = [
                        {
                            "thread_id": hashlib.sha1(f"douyin:{it['senderName']}".encode()).hexdigest()[:12],
                            "message_id": hashlib.sha1(f"douyin:{it['senderName']}:{it['text']}".encode()).hexdigest()[:14],
                            "sender_name": it["senderName"],
                            "text": it["text"],
                            "context_summary": "抖音私信",
                            "msg_ts": now_ts,
                            "url": spec["dmUrl"],
                        }
                        for it in r_dm["items"]
                        if it.get("senderName") and it.get("text")
                    ]
                    dms_saved += upsert_dm_messages(conn, "douyin", norm_dm)["saved"]
            except Exception as exc:
                errors.append(f"抖音私信: {exc}")

    elif pid == "xhs":
        st_c = cdp.chrome_status(c)
        if not st_c.get("online"):
            st_c = cdp.ensure_chrome(c, foreground=True)
        port_c = int(st_c.get("port") or 9333)
        tid_c, ws_c = cdp.create_blank_tab(port_c)
        mid_c, futs_c, pending_c, mention_bodies = 0, {}, {}, []
        try:
            async with websockets.connect(ws_c, max_size=32 * 1024 * 1024) as ws:
                async def send_c(m: str, p: dict[str, Any] | None = None) -> dict[str, Any]:
                    nonlocal mid_c
                    mid_c += 1
                    i = mid_c
                    fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
                    futs_c[i] = fut
                    await ws.send(json.dumps({"id": i, "method": m, "params": p or {}}))
                    return await asyncio.wait_for(fut, timeout=20.0)

                async def grab_mention(rid: str) -> None:
                    try:
                        rb = await send_c("Network.getResponseBody", {"requestId": rid})
                        body = rb.get("body", "")
                        if body and body.strip().startswith("{"):
                            mention_bodies.append(json.loads(body))
                    except Exception:
                        pass

                async def reader_c() -> None:
                    async for raw in ws:
                        msg = json.loads(raw)
                        if "id" in msg:
                            fut = futs_c.pop(msg["id"], None)
                            if fut and not fut.done():
                                if "error" in msg:
                                    fut.set_exception(RuntimeError(str(msg["error"])))
                                else:
                                    fut.set_result(msg.get("result", {}))
                        else:
                            m = msg.get("method", "")
                            p = msg.get("params", {})
                            if m == "Network.responseReceived":
                                resp_obj = p.get("response") or {}
                                u = str(resp_obj.get("url") or "")
                                mime = str(resp_obj.get("mimeType") or "").lower()
                                status_code = int(resp_obj.get("status") or 0)
                                if "you/mentions" in u.lower() and status_code == 200 and "json" in mime:
                                    pending_c[p["requestId"]] = u
                            elif m == "Network.loadingFinished":
                                rid = p.get("requestId")
                                if rid in pending_c:
                                    pending_c.pop(rid, None)
                                    asyncio.create_task(grab_mention(rid))

                rt_c = asyncio.create_task(reader_c())
                await send_c("Page.enable")
                await send_c("Network.enable")
                await send_c("Runtime.enable")
                try:
                    await send_c("Page.bringToFront")
                except Exception:
                    pass

                async def eval_c(expr: str) -> Any:
                    r = await send_c("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
                    return (r.get("result") or {}).get("value")

                # 1) 等 /explore Vue 水合完成后 SPA 切入「通知」→「评论和@」
                await send_c("Page.navigate", {"url": "https://www.xiaohongshu.com/explore"})
                notif_clicked = False
                for _ in range(16):
                    await asyncio.sleep(0.5)
                    href_now = str(await eval_c("location.href") or "").lower()
                    if "/login" in href_now:
                        auth_expired = True
                        break
                    hydrated = await eval_c("Boolean(document.readyState === 'complete' && document.querySelectorAll('section.note-item, #exploreFeeds section, .feeds-container section').length >= 3)")
                    if hydrated:
                        await asyncio.sleep(0.8)
                        clicked = await eval_c("""(() => {
                          const a = Array.from(document.querySelectorAll('a')).find(x => (x.getAttribute('href')||'').includes('/notification'));
                          if (a) { a.click(); return true; }
                          return false;
                        })()""")
                        if clicked:
                            notif_clicked = True
                            break

                if not auth_expired:
                    if not notif_clicked:
                        await eval_c("""(() => {
                          const a = Array.from(document.querySelectorAll('a')).find(x => (x.getAttribute('href')||'').includes('/notification'));
                          if (a) a.click();
                        })()""")
                    await asyncio.sleep(2.0)
                    for _ in range(10):
                        if mention_bodies:
                            break
                        tab_ok = await eval_c("""(() => {
                          const item = Array.from(document.querySelectorAll('.reds-tab-item, .tab-item, div, span, button')).find(e => (e.innerText||'').trim() === '评论和@');
                          if (item) { item.click(); return true; }
                          return false;
                        })()""")
                        await asyncio.sleep(0.8)
                        if tab_ok:
                            break
                    for _ in range(14):
                        await asyncio.sleep(0.5)
                        if any(((mb.get("data") or {}).get("message_list")) for mb in mention_bodies):
                            await asyncio.sleep(0.5)
                            break
                        if await eval_c("Boolean(/评论了你的笔记|回复了你的评论|@了你/.test(document.body?.innerText || ''))"):
                            await asyncio.sleep(0.5)
                            break

                    norm_cm: list[dict[str, Any]] = []
                    for mb in mention_bodies:
                        for ml in (((mb.get("data") or {}).get("message_list")) or []):
                            if not isinstance(ml, dict):
                                continue
                            u = ml.get("user_info") or {}
                            ci = ml.get("comment_info") or {}
                            ii = ml.get("item_info") or {}
                            text = str(ci.get("content") or ml.get("title") or "").strip()
                            author = str(u.get("nickname") or "小红书用户").strip()
                            cid = str(ci.get("id") or ml.get("id") or "").strip()
                            wid = str(ii.get("id") or "xhs_notif").strip()
                            wtitle = str(ii.get("content") or ii.get("title") or "小红书笔记").strip()[:60]
                            ts = int(ml.get("time") or 0)
                            if ts > 10**12:
                                ts = ts // 1000
                            if cid and text:
                                norm_cm.append({
                                    "work_id": wid,
                                    "comment_id": cid,
                                    "work_title": wtitle,
                                    "author_name": author,
                                    "text": text,
                                    "comment_ts": ts or int(time.time()),
                                })
                    if not norm_cm:
                        dom_cm = await eval_c("""(() => {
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
                        })()""")
                        now_ts = int(time.time())
                        for it in (dom_cm or []):
                            norm_cm.append({
                                "work_id": "xhs_notif",
                                "comment_id": hashlib.sha1(f"xhs:{it['authorName']}:{it['text']}".encode()).hexdigest()[:14],
                                "work_title": "小红书评论和@",
                                "author_name": it["authorName"],
                                "text": it["text"],
                                "comment_ts": now_ts,
                            })
                    if norm_cm:
                        comments_saved += upsert_platform_comments(conn, "xhs", norm_cm)["saved"]

                    # 2) 私信页 + 展开「陌生人消息」
                    await send_c("Page.navigate", {"url": spec["dmUrl"]})
                    await asyncio.sleep(4.5)
                    dm_rows = await eval_c("""(async () => {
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
                    })()""")
                    now_ts = int(time.time())
                    norm_dm, seen_dm = [], set()
                    for it in (dm_rows or []):
                        name = str(it.get("name") or "").strip()
                        summ = str(it.get("summary") or "").strip()
                        if not name or not summ:
                            continue
                        if name in ("陌生人消息", "薯条小助手", "小红书官方", "系统通知", "消息通知", "用户已注销"):
                            continue
                        if not it.get("isStranger") and ("群" in name or re.match(r"^[^:：]{1,16}[:：]\s*@", summ)):
                            continue
                        if summ in ("我们已相互关注，开始聊天吧", "[表情]", "[图片]") or "对方账号异常" in summ or "已被限制登录" in summ:
                            continue
                        key = f"{name}::{summ}"
                        if key in seen_dm:
                            continue
                        seen_dm.add(key)
                        norm_dm.append({
                            "thread_id": hashlib.sha1(f"xhs:{name}".encode()).hexdigest()[:12],
                            "message_id": hashlib.sha1(f"xhs:{name}:{summ}".encode()).hexdigest()[:14],
                            "sender_name": name,
                            "text": summ,
                            "context_summary": "陌生人私信" if it.get("isStranger") else "好友私信",
                            "msg_ts": _parse_cn_rel_time(str(it.get("time") or ""), now_ts),
                            "url": spec["dmUrl"],
                        })
                    if norm_dm:
                        dms_saved += upsert_dm_messages(conn, "xhs", norm_dm)["saved"]

                rt_c.cancel()
        except Exception as exc:
            errors.append(f"小红书: {exc}")
        finally:
            cdp.close_tab(port_c, tid_c)

    elif pid == "channels":
        ch_js = """(async () => {
          const auth = await fetch('/cgi-bin/mmfinderassistant-bin/auth/auth_data', {
            method: 'POST', credentials: 'include', headers: {'Content-Type': 'application/json'}, body: '{}'
          }).then(r => r.json()).catch(() => null);
          if (!auth || auth.errCode !== 0) {
            return [{ _authExpired: true, errCode: auth ? auth.errCode : -1 }];
          }
          const cm = await fetch('/cgi-bin/mmfinderassistant-bin/comment/comment_list', {
            method: 'POST', credentials: 'include', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ pageSize: 30, currentPage: 1, reqScene: 7 })
          }).then(r => r.json()).catch(() => null);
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
        try:
            r_cm = await _scan_tab_cdp(c, url=spec["commentUrl"], login_hints=("/login", "login"), js_extract=ch_js, wait_s=4.5)
            rows = r_cm.get("items") or []
            if r_cm.get("authExpired") or (rows and isinstance(rows[0], dict) and rows[0].get("_authExpired")):
                auth_expired = True
            elif rows:
                now_ts = int(time.time())
                norm = [
                    {
                        "work_id": it.get("workId") or "channels",
                        "comment_id": it.get("commentId") or hashlib.sha1(f"ch:{it['authorName']}:{it['text']}".encode()).hexdigest()[:14],
                        "work_title": it.get("workTitle") or "视频号作品",
                        "author_name": it["authorName"],
                        "text": it["text"],
                        "comment_ts": int(it.get("ts") or now_ts),
                    }
                    for it in rows
                ]
                comments_saved += upsert_platform_comments(conn, "channels", norm)["saved"]
        except Exception as exc:
            errors.append(f"视频号: {exc}")

    elif pid == "x":
        cm_js = """(() => {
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
        try:
            r_cm = await _scan_tab_cdp(c, url=spec["commentUrl"], login_hints=("/i/flow/login", "/login"), js_extract=cm_js, wait_s=6.0)
            if r_cm.get("authExpired"):
                auth_expired = True
            elif r_cm.get("items"):
                now_ts = int(time.time())
                norm = []
                for it in r_cm["items"]:
                    m_st = re.search(r"/status/(\d+)", str(it.get("href") or ""))
                    cid = m_st.group(1) if m_st else hashlib.sha1(f"x:{it['authorName']}:{it['text']}".encode()).hexdigest()[:14]
                    norm.append({
                        "work_id": "x_mentions",
                        "comment_id": cid,
                        "work_title": "X 提及与回复",
                        "author_name": it["authorName"],
                        "text": it["text"],
                        "comment_ts": now_ts,
                    })
                comments_saved += upsert_platform_comments(conn, "x", norm)["saved"]
        except Exception as exc:
            errors.append(f"X 提及: {exc}")

    now_str = db.now_iso()
    if auth_expired:
        conn.execute(
            """INSERT INTO platform_status(platform, state, detail, checked_at, updated_at)
               VALUES (?, 'warn', ?, ?, ?)
               ON CONFLICT(platform) DO UPDATE SET state='warn', detail=excluded.detail, checked_at=excluded.checked_at, updated_at=excluded.updated_at""",
            (pid, f"{spec['name']}登录已失效，请点「打开登录页」重新扫码", now_str, now_str),
        )
    elif not blocked_captcha and not errors:
        conn.execute(
            """INSERT INTO platform_status(platform, state, detail, checked_at, updated_at)
               VALUES (?, 'ok', ?, ?, ?)
               ON CONFLICT(platform) DO UPDATE SET state='ok', detail=excluded.detail, checked_at=excluded.checked_at, updated_at=excluded.updated_at""",
            (pid, f"已登录（最近同步：评论 {comments_saved} · 私信 {dms_saved}）", now_str, now_str),
        )

    status_str = "warn" if (auth_expired or blocked_captcha or errors) else "ok"
    err_msg = "登录已过期，请重新扫码" if auth_expired else ("触发验证码已暂停" if blocked_captcha else "；".join(errors)[:160])
    conn.execute(
        """INSERT INTO platform_sync_state(platform, kind, status, count, error_msg, last_attempt_at, last_success_at)
           VALUES (?, 'ops', ?, ?, ?, ?, ?)
           ON CONFLICT(platform, kind) DO UPDATE SET
             status=excluded.status, count=excluded.count, error_msg=excluded.error_msg,
             last_attempt_at=excluded.last_attempt_at,
             last_success_at=CASE WHEN excluded.status='ok' THEN excluded.last_success_at ELSE platform_sync_state.last_success_at END""",
        (pid, status_str, comments_saved + dms_saved, err_msg, now_str, now_str),
    )
    conn.execute("INSERT OR REPLACE INTO kv(k, v) VALUES ('ops_hub_last_sync', ?)", (now_str,))
    db.log_event(conn, spec["name"], "同步评论与私信", f"评论 {comments_saved} · 私信 {dms_saved}" + (f" · {err_msg}" if err_msg else ""))
    conn.commit()
    return {
        "ok": not auth_expired and not blocked_captcha,
        "platform": pid,
        "commentsScanned": comments_saved,
        "dmsScanned": dms_saved,
        "authExpired": auth_expired,
        "blockedCaptcha": blocked_captcha,
        "error": err_msg,
        "hub": build_ops_hub(conn, c),
    }


async def scan_all_ops_cdp(conn: sqlite3.Connection, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    c = cfg or config.load_config()
    results = []
    for spec in OPS_PLATFORMS:
        res = await scan_ops_platform_cdp(conn, spec["id"], cfg=c)
        results.append({k: v for k, v in res.items() if k != "hub"})
    return {"ok": True, "results": results, "hub": build_ops_hub(conn, c)}


# ==================== 粉丝群 · 每日日报/问卷节奏 · 线上问卷回流与微信变现漏斗 ====================

def upsert_ops_group(
    conn: sqlite3.Connection,
    *,
    platform: str,
    name: str,
    group_id: str = "",
    tier: str = "free_local",
    member_count: int | None = None,
    entry_hint: str = "",
    daily_enabled: bool | None = None,
    survey_interval_days: int | None = None,
) -> dict[str, Any]:
    pid = (platform or "douyin").strip().lower()
    if pid not in OPS_GROUP_PLATFORMS:
        pid = "douyin"
    clean_name = (name or "").strip()[:60]
    if not clean_name:
        raise ValueError("群名称不能为空")
    gid = (group_id or "").strip() or f"{pid}_{hashlib.sha1(f'{pid}:{clean_name}'.encode()).hexdigest()[:10]}"
    tier_val = "paid_199" if tier == "paid_199" or pid == "wechat" else "free_local"
    now_iso = db.now_iso()
    today = _today_str()

    ex = conn.execute("SELECT * FROM ops_groups WHERE id=?", (gid,)).fetchone()
    if ex:
        new_count = int(member_count) if member_count is not None and int(member_count) >= 0 else int(ex["member_count"] or 0)
        new_daily = int(1 if daily_enabled else 0) if daily_enabled is not None else int(ex["daily_enabled"] or 1)
        new_interval = max(1, int(survey_interval_days)) if survey_interval_days is not None else int(ex["survey_interval_days"] or 3)
        new_hint = entry_hint if entry_hint != "" else str(ex["entry_hint"] or "")
        conn.execute(
            """UPDATE ops_groups
               SET platform=?, name=?, tier=?, member_count=?, entry_hint=?,
                   daily_enabled=?, survey_interval_days=?, updated_at=?
               WHERE id=?""",
            (pid, clean_name, tier_val, new_count, new_hint, new_daily, new_interval, now_iso, gid),
        )
    else:
        new_count = max(0, int(member_count or 0))
        new_daily = 1 if (daily_enabled is None or daily_enabled) else 0
        new_interval = max(1, int(survey_interval_days or 3))
        conn.execute(
            """INSERT INTO ops_groups(
                 id, platform, name, tier, member_count, entry_hint,
                 daily_enabled, survey_interval_days, last_daily_sent_at, last_survey_sent_at,
                 created_at, updated_at
               ) VALUES (?,?,?,?,?,?,?,?, '', '', ?, ?)""",
            (gid, pid, clean_name, tier_val, new_count, entry_hint, new_daily, new_interval, now_iso, now_iso),
        )

    if member_count is not None and int(member_count) >= 0:
        conn.execute(
            """INSERT INTO ops_group_snapshots(group_id, day, member_count, recorded_at)
               VALUES (?,?,?,?)
               ON CONFLICT(group_id, day) DO UPDATE SET
                 member_count=excluded.member_count, recorded_at=excluded.recorded_at""",
            (gid, today, int(member_count), now_iso),
        )
    conn.commit()
    return dict(conn.execute("SELECT * FROM ops_groups WHERE id=?", (gid,)).fetchone())


def delete_ops_group(conn: sqlite3.Connection, group_id: str) -> bool:
    gid = (group_id or "").strip()
    if not gid:
        return False
    conn.execute("DELETE FROM ops_group_snapshots WHERE group_id=?", (gid,))
    conn.execute("DELETE FROM ops_group_broadcasts WHERE group_id=?", (gid,))
    cur = conn.execute("DELETE FROM ops_groups WHERE id=?", (gid,))
    conn.commit()
    return cur.rowcount > 0


def record_ops_broadcast(
    conn: sqlite3.Connection,
    *,
    kind: str,
    group_ids: list[str] | None = None,
    title: str = "",
    content: str = "",
) -> dict[str, Any]:
    k = "survey" if (kind or "").strip().lower() == "survey" else "daily"
    today = _today_str()
    now_iso = db.now_iso()
    if group_ids:
        targets = [g.strip() for g in group_ids if g and g.strip()]
    else:
        rows = conn.execute("SELECT id FROM ops_groups WHERE daily_enabled=1 OR tier='free_local'").fetchall()
        targets = [str(r["id"]) for r in rows]
    if not targets:
        targets = ["__all__"]

    for gid in targets:
        conn.execute(
            "INSERT INTO ops_group_broadcasts(group_id, kind, day, title, content, sent_at) VALUES (?,?,?,?,?,?)",
            (gid, k, today, (title or "")[:120], (content or "")[:2000], now_iso),
        )
        if gid != "__all__":
            col = "last_survey_sent_at" if k == "survey" else "last_daily_sent_at"
            conn.execute(f"UPDATE ops_groups SET {col}=?, updated_at=? WHERE id=?", (now_iso, now_iso, gid))
    db.log_event(conn, "粉丝群", "打卡群发日报" if k == "daily" else "打卡群发问卷", f"{len(targets)} 个群 · {today}")
    conn.commit()
    return {"ok": True, "kind": k, "count": len(targets), "day": today}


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


def upsert_ops_intake_lead(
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
    conn.commit()
    return dict(conn.execute("SELECT * FROM ops_intake_leads WHERE id=?", (lid,)).fetchone())


def update_ops_intake_stage(
    conn: sqlite3.Connection,
    lead_id: str,
    *,
    stage: str,
    amount: int | None = None,
) -> dict[str, Any]:
    st = (stage or "new").strip()
    if st not in OPS_INTAKE_STAGE_MAP:
        raise ValueError(f"无效阶段：{st}")
    row = conn.execute("SELECT * FROM ops_intake_leads WHERE id=?", (lead_id,)).fetchone()
    if not row:
        raise ValueError("未找到该问卷线索")
    meta = OPS_INTAKE_STAGE_MAP[st]
    cur_amt = int(row["amount"] or 0)
    if amount is not None and int(amount) >= 0:
        new_amt = int(amount)
    elif meta["paid"] and cur_amt == 0:
        new_amt = int(meta["defaultAmount"])
    else:
        new_amt = cur_amt

    client_id = row["client_id"]
    now_iso = db.now_iso()
    if meta["paid"]:
        stage_cn = {"paid_199": "¥199 实战群", "consult_booked": "已成交 1v1", "coaching_closed": "已成交陪跑"}.get(st, "已成交")
        if client_id:
            conn.execute("UPDATE clients SET stage=?, amount=? WHERE id=?", (stage_cn, new_amt, client_id))
        else:
            src_txt = f"需求问卷 · 微信:{row['wechat']}" if row["wechat"] else "需求问卷"
            cur = conn.execute(
                "INSERT INTO clients(name, niche, stage, amount, source, next_step, note, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (row["name"] or "问卷客户", "需求问卷", stage_cn, new_amt, src_txt, meta["label"], (row["message"] or "")[:300], now_iso),
            )
            client_id = cur.lastrowid

    conn.execute(
        "UPDATE ops_intake_leads SET stage=?, amount=?, client_id=?, updated_at=? WHERE id=?",
        (st, new_amt, client_id, now_iso, lead_id),
    )
    conn.commit()
    return dict(conn.execute("SELECT * FROM ops_intake_leads WHERE id=?", (lead_id,)).fetchone())


def sync_consultation_intake(
    conn: sqlite3.Connection,
    cfg: dict[str, Any] | None = None,
    *,
    password: str = "",
) -> dict[str, Any]:
    c = cfg or config.load_config()
    origin = str(c.get("surveyAdminOrigin") or "https://park-ai-intel.com").rstrip("/")
    pwd = (password or "").strip() or str(c.get("surveyAdminPassword") or "").strip()
    if not pwd:
        return {"ok": False, "synced": 0, "error": "请先填写问卷后台密码（仅保存在本机配置）"}
    if password and password.strip():
        try:
            config.save_config({"surveyAdminPassword": password.strip()})
        except Exception:
            pass

    try:
        with httpx.Client(timeout=15.0, follow_redirects=True) as client:
            r_login = client.post(
                f"{origin}/api/consultation/session",
                json={"password": pwd},
                headers={"Origin": origin, "Referer": f"{origin}/consultation-admin"},
            )
            if r_login.status_code != 200:
                msg = ""
                try:
                    msg = str(r_login.json().get("error") or "")
                except Exception:
                    pass
                return {"ok": False, "synced": 0, "error": msg or f"问卷后台登录失败（HTTP {r_login.status_code}）"}
            r_list = client.get(f"{origin}/api/consultation/admin?page=0", headers={"Origin": origin})
            if r_list.status_code != 200:
                return {"ok": False, "synced": 0, "error": f"读取问卷列表失败（HTTP {r_list.status_code}）"}
            data = r_list.json()
            entries = data.get("entries") or []
    except Exception as exc:
        return {"ok": False, "synced": 0, "error": f"连接问卷后台失败：{exc}"}

    synced = 0
    for e in entries:
        if not isinstance(e, dict) or not e.get("id"):
            continue
        upsert_ops_intake_lead(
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
        synced += 1
    conn.execute("INSERT OR REPLACE INTO kv(k, v) VALUES ('ops_intake_last_sync', ?)", (db.now_iso(),))
    db.log_event(conn, "需求问卷", "同步线上答卷", f"共同步 {synced} 份真实答卷")
    conn.commit()
    return {"ok": True, "synced": synced, "total": int(data.get("total") or synced), "error": ""}


async def sync_ops_groups_cdp(conn: sqlite3.Connection, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    c = cfg or config.load_config()
    st = cdp.chrome_status(c)
    if not st.get("online"):
        return {"ok": False, "discovered": 0, "error": "专用 Chrome 未启动，请先去「设置与登录」打开浏览器"}
    port = int(st.get("port") or 9333)
    owner_hints = ("park", "工作台", "ai世界", "ai 日报", "粉丝群", "一人公司")
    discovered: list[dict[str, Any]] = []
    errors: list[str] = []

    tid, ws_url = cdp.create_blank_tab(port)
    mid, futs = 0, {}
    try:
        async with websockets.connect(ws_url, max_size=32 * 1024 * 1024) as ws:
            async def send(m: str, p: dict[str, Any] | None = None) -> dict[str, Any]:
                nonlocal mid
                mid += 1
                i = mid
                fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
                futs[i] = fut
                await ws.send(json.dumps({"id": i, "method": m, "params": p or {}}))
                return await asyncio.wait_for(fut, timeout=18.0)

            async def reader() -> None:
                async for raw in ws:
                    msg = json.loads(raw)
                    if "id" in msg:
                        f = futs.pop(msg["id"], None)
                        if f and not f.done():
                            f.set_result(msg.get("result", {}))

            rt = asyncio.create_task(reader())
            await send("Page.enable")
            await send("Runtime.enable")
            try:
                await send("Page.bringToFront")
            except Exception:
                pass

            async def ev(expr: str) -> Any:
                r = await send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
                return (r.get("result") or {}).get("value")

            try:
                await send("Page.navigate", {"url": "https://creator.douyin.com/creator-micro/data/following/chat"})
                for _ in range(18):
                    await asyncio.sleep(0.8)
                    txt = str(await ev("document.body?.innerText || ''") or "")
                    if "群消息" in txt and "加载中，请稍候" not in txt:
                        break
                dy_groups = await ev("""(async () => {
                  const tab = Array.from(document.querySelectorAll('div, span, button')).find(e => (e.innerText || '').trim() === '群消息');
                  if (tab) { tab.click(); await new Promise(r => setTimeout(r, 1400)); }
                  const out = [], seen = new Set();
                  for (const el of document.querySelectorAll('div, li')) {
                    const txt = (el.innerText || '').trim();
                    if (!txt || txt.length > 90 || !txt.includes('\\n')) continue;
                    const lines = txt.split('\\n').map(s => s.trim()).filter(Boolean);
                    const name = lines[0] || '';
                    if (name.length >= 2 && name.length <= 36 && !/^(全部|朋友私信|陌生人私信|群消息|全选|私信管理|\\d+|\\d{2}-\\d{2})$/.test(name)) {
                      if (!seen.has(name) && lines.some(l => /^\\d{2}-\\d{2}$|^\\d{1,2}:\\d{2}$|昨天|刚刚|新类型消息/.test(l))) {
                        seen.add(name);
                        const m = txt.match(/[（(](\\d{1,5})[)）]/);
                        out.push({ name, memberCount: m ? parseInt(m[1], 10) : null });
                      }
                    }
                  }
                  return out.slice(0, 20);
                })()""")
                for g in (dy_groups or []):
                    nm = str(g.get("name") or "").strip()
                    if nm and any(h in nm.lower() for h in owner_hints):
                        discovered.append({"platform": "douyin", "name": nm, "memberCount": g.get("memberCount")})
            except Exception as exc:
                errors.append(f"抖音群: {exc}")

            try:
                await send("Page.navigate", {"url": "https://www.xiaohongshu.com/chat?channel_id=&channel_type=web_engagement_notification_page"})
                await asyncio.sleep(4.0)
                xhs_groups = await ev("""(() => {
                  const out = [];
                  for (const el of document.querySelectorAll('.xhs-im-conv-item')) {
                    const name = (el.querySelector('.xhs-im-conv-item__name')?.innerText || '').trim();
                    const summ = (el.querySelector('.xhs-im-conv-item__summary-text')?.innerText || '').trim();
                    if (name && (name.includes('群') || /^[^:：]{1,16}[:：]\\s/.test(summ))) {
                      const m = name.match(/[（(](\\d{1,5})[)）]/);
                      out.push({ name, memberCount: m ? parseInt(m[1], 10) : null });
                    }
                  }
                  return out.slice(0, 15);
                })()""")
                for g in (xhs_groups or []):
                    nm = str(g.get("name") or "").strip()
                    if nm and any(h in nm.lower() for h in owner_hints):
                        discovered.append({"platform": "xhs", "name": nm, "memberCount": g.get("memberCount")})
            except Exception as exc:
                errors.append(f"小红书群: {exc}")

            rt.cancel()
    finally:
        cdp.close_tab(port, tid)

    for g in discovered:
        mc = g["memberCount"] if isinstance(g.get("memberCount"), int) and g["memberCount"] >= 0 else None
        upsert_ops_group(conn, platform=g["platform"], name=g["name"], tier="free_local", member_count=mc)

    return {"ok": True, "discovered": len(discovered), "groups": discovered, "error": "；".join(errors)}


def _build_group_survey_pack(cfg: dict[str, Any]) -> list[dict[str, str]]:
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


def build_ops_funnel(conn: sqlite3.Connection, cfg: dict[str, Any] | None = None, *, window: str = "7d") -> dict[str, Any]:
    c = cfg or config.load_config()
    w = (window or "7d").strip().lower()
    if w not in ("today", "yesterday", "7d", "all"):
        w = "7d"
    start_ts, end_ts, start_day, end_day = _window_bounds(w)
    today = _today_str()
    yesterday = _day_offset(1)

    cm_rows = conn.execute(
        "SELECT platform, status, comment_ts, collected_at, replied_text, replied_at, intent, intent_score, lead_tier FROM comment_leads WHERE platform IN ('xhs','douyin','channels','x')"
    ).fetchall()
    dm_rows = conn.execute(
        "SELECT platform, status, msg_ts, collected_at, replied_text, replied_at, needs_reply FROM dm_messages WHERE platform IN ('xhs','douyin','channels','x')"
    ).fetchall()

    recv_comments = recv_dms = needs_reply_win = handled_manual = 0
    for r in cm_rows:
        ts = int(r["comment_ts"] or 0) or _parse_iso_to_ts(str(r["collected_at"] or ""))
        if start_ts <= ts < end_ts:
            recv_comments += 1
            if comment_needs_reply(
                status=str(r["status"] or "pending"),
                intent=str(r["intent"] or "general"),
                intent_score=int(r["intent_score"] or 0),
                lead_tier=str(r["lead_tier"] or "C"),
                replied_text=str(r["replied_text"] or ""),
            ):
                needs_reply_win += 1
        rep_ts = _parse_iso_to_ts(str(r["replied_at"] or ""))
        if rep_ts and start_ts <= rep_ts < end_ts:
            handled_manual += 1
        elif (r["replied_text"] or r["status"] in ("replied", "converted")) and w == "all" and not rep_ts:
            handled_manual += 1

    for r in dm_rows:
        ts = int(r["msg_ts"] or 0) or _parse_iso_to_ts(str(r["collected_at"] or ""))
        if start_ts <= ts < end_ts:
            recv_dms += 1
            is_done = bool(r["replied_text"] or r["status"] in ("replied", "converted", "ignored"))
            if int(r["needs_reply"] or 0) and not is_done:
                needs_reply_win += 1
        rep_ts = _parse_iso_to_ts(str(r["replied_at"] or ""))
        if rep_ts and start_ts <= rep_ts < end_ts:
            handled_manual += 1
        elif (r["replied_text"] or r["status"] in ("replied", "converted")) and w == "all" and not rep_ts:
            handled_manual += 1

    recv_total = recv_comments + recv_dms
    reply_rate = round(handled_manual * 100.0 / recv_total, 1) if recv_total > 0 else 0.0

    group_rows = [dict(r) for r in conn.execute("SELECT * FROM ops_groups ORDER BY tier ASC, member_count DESC, updated_at DESC").fetchall()]
    snap_rows = conn.execute("SELECT group_id, day, member_count FROM ops_group_snapshots ORDER BY day ASC").fetchall()
    snaps_by_gid: dict[str, list[tuple[str, int]]] = {}
    for sr in snap_rows:
        snaps_by_gid.setdefault(str(sr["group_id"]), []).append((str(sr["day"]), int(sr["member_count"] or 0)))

    def _delta_for_group(gid: str, cur_count: int) -> tuple[int, int]:
        hist = snaps_by_gid.get(gid) or []
        if len(hist) < 2:
            return 0, 0
        before_today = [cnt for d, cnt in hist if d < today]
        today_val = next((cnt for d, cnt in reversed(hist) if d == today), cur_count)
        today_delta = max(0, today_val - before_today[-1]) if before_today else 0
        if w == "today":
            win_delta = today_delta
        elif w == "yesterday":
            y_val = next((cnt for d, cnt in reversed(hist) if d == yesterday), None)
            before_y = [cnt for d, cnt in hist if d < yesterday]
            win_delta = max(0, y_val - before_y[-1]) if (y_val is not None and before_y) else 0
        elif w == "all":
            win_delta = max(0, cur_count - hist[0][1])
        else:
            before_w = [cnt for d, cnt in hist if d < start_day]
            base = before_w[-1] if before_w else hist[0][1]
            win_delta = max(0, cur_count - base)
        return today_delta, win_delta

    groups_out: list[dict[str, Any]] = []
    local_members = paid_members = local_groups_cnt = paid_groups_cnt = joined_delta_total = 0
    daily_target_cnt = daily_sent_today_cnt = 0
    last_survey_any = ""

    for g in group_rows:
        gid = str(g["id"])
        pid = str(g["platform"])
        mc = int(g["member_count"] or 0)
        td, wd = _delta_for_group(gid, mc)
        if g["tier"] == "paid_199":
            paid_groups_cnt += 1
            paid_members += mc
        else:
            local_groups_cnt += 1
            local_members += mc
            joined_delta_total += wd
        sent_today = str(g.get("last_daily_sent_at") or "").startswith(today)
        if int(g.get("daily_enabled") or 0):
            daily_target_cnt += 1
            if sent_today:
                daily_sent_today_cnt += 1
        ls = str(g.get("last_survey_sent_at") or "")
        if ls > last_survey_any:
            last_survey_any = ls
        days_since_survey: int | None = None
        if ls:
            ls_ts = _parse_iso_to_ts(ls)
            if ls_ts:
                days_since_survey = max(0, int((time.time() - ls_ts) // 86400))
        pmeta = OPS_GROUP_PLATFORMS.get(pid, OPS_GROUP_PLATFORMS["douyin"])
        groups_out.append({
            "id": gid,
            "platform": pid,
            "platformName": pmeta["name"],
            "openUrl": pmeta["openUrl"],
            "name": str(g["name"]),
            "tier": str(g["tier"]),
            "memberCount": mc,
            "todayDelta": td,
            "windowDelta": wd,
            "entryHint": str(g.get("entry_hint") or ""),
            "dailyEnabled": bool(int(g.get("daily_enabled") or 0)),
            "surveyIntervalDays": int(g.get("survey_interval_days") or 3),
            "dailySentToday": sent_today,
            "lastDailySentAt": str(g.get("last_daily_sent_at") or ""),
            "lastSurveySentAt": ls,
            "daysSinceSurvey": days_since_survey,
        })

    b_rows = [dict(r) for r in conn.execute("SELECT * FROM ops_group_broadcasts ORDER BY id DESC LIMIT 20").fetchall()]
    global_daily_today = any(b["kind"] == "daily" and b["day"] == today for b in b_rows)
    if not last_survey_any:
        for b in b_rows:
            if b["kind"] == "survey":
                last_survey_any = str(b["sent_at"] or "")
                break

    survey_interval = max(1, int(c.get("surveyIntervalDays") or 3))
    survey_days_since: int | None = None
    if last_survey_any:
        ls_ts = _parse_iso_to_ts(last_survey_any)
        if ls_ts:
            survey_days_since = max(0, int((time.time() - ls_ts) // 86400))
    survey_due = (survey_days_since is None) or (survey_days_since >= survey_interval)
    daily_pack = daily.build_group_daily_pack(c)
    survey_pack = _build_group_survey_pack(c)

    lead_rows = [dict(r) for r in conn.execute("SELECT * FROM ops_intake_leads ORDER BY submitted_at DESC, updated_at DESC LIMIT 200").fetchall()]
    leads_out: list[dict[str, Any]] = []
    intake_window_cnt = new_cnt = wechat_added_cnt = paid_199_cnt = consult_cnt = coaching_cnt = revenue_total = 0

    for lr in lead_rows:
        sub_ts = _parse_iso_to_ts(str(lr.get("submitted_at") or ""))
        if start_ts <= sub_ts < end_ts:
            intake_window_cnt += 1
        st = str(lr.get("stage") or "new")
        amt = int(lr.get("amount") or 0)
        if st == "new":
            new_cnt += 1
        elif st == "wechat_added":
            wechat_added_cnt += 1
        elif st == "paid_199":
            paid_199_cnt += 1
            revenue_total += amt
        elif st == "consult_booked":
            consult_cnt += 1
            revenue_total += amt
        elif st == "coaching_closed":
            coaching_cnt += 1
            revenue_total += amt
        try:
            topics = json.loads(lr.get("topics_json") or "[]")
            if not isinstance(topics, list):
                topics = []
        except Exception:
            topics = []
        leads_out.append({
            "id": str(lr["id"]),
            "source": str(lr.get("source") or "manual"),
            "name": str(lr.get("name") or ""),
            "wechat": str(lr.get("wechat") or ""),
            "topics": topics,
            "message": str(lr.get("message") or ""),
            "budgetLabel": str(lr.get("budget_label") or ""),
            "serviceMode": str(lr.get("service_mode") or "demand"),
            "intentTier": str(lr.get("intent_tier") or "free"),
            "stage": st,
            "stageLabel": (OPS_INTAKE_STAGE_MAP.get(st) or OPS_INTAKE_STAGES[0])["label"],
            "amount": amt,
            "submittedAt": str(lr.get("submitted_at") or ""),
        })

    paid_total = paid_199_cnt + consult_cnt + coaching_cnt
    join_rate = round(joined_delta_total * 100.0 / handled_manual, 1) if (handled_manual > 0 and joined_delta_total > 0) else 0.0
    last_intake_sync_row = conn.execute("SELECT v FROM kv WHERE k='ops_intake_last_sync'").fetchone()

    return {
        "window": w,
        "windowRange": {"startDay": start_day, "endDay": end_day},
        "stages": {
            "received": {"total": recv_total, "comments": recv_comments, "dms": recv_dms, "needsReply": needs_reply_win},
            "handled": {"total": handled_manual, "replyRate": reply_rate},
            "groups": {
                "totalGroups": len(groups_out),
                "localGroups": local_groups_cnt,
                "paidGroups": paid_groups_cnt,
                "totalMembers": local_members + paid_members,
                "localMembers": local_members,
                "paidMembers": paid_members,
                "joinedDelta": joined_delta_total,
                "joinRate": join_rate,
            },
            "cadence": {
                "dailyDate": daily_pack["day"],
                "dailyTitle": daily_pack["title"],
                "dailyBullets": daily_pack["bullets"],
                "dailyUrl": daily_pack["url"],
                "dailyDraft": daily_pack["draft"],
                "dailySentToday": daily_sent_today_cnt if daily_target_cnt > 0 else (1 if global_daily_today else 0),
                "dailyTargetGroups": daily_target_cnt,
                "dailyDone": (daily_sent_today_cnt >= daily_target_cnt and daily_target_cnt > 0) or (daily_target_cnt == 0 and global_daily_today),
                "surveyUrl": str(c.get("surveyUrl") or "https://park-ai-intel.com/consultation"),
                "surveyIntervalDays": survey_interval,
                "surveyDaysSince": survey_days_since,
                "surveyDue": survey_due,
                "lastSurveyAt": last_survey_any,
                "surveyDrafts": survey_pack,
            },
            "intake": {
                "windowCount": intake_window_cnt,
                "totalCount": len(leads_out),
                "newCount": new_cnt,
                "wechatAddedCount": wechat_added_cnt,
                "paid199Count": paid_199_cnt,
                "consultCount": consult_cnt,
                "coachingCount": coaching_cnt,
                "paidTotal": paid_total,
                "revenueTotal": revenue_total,
                "lastSyncAt": str(last_intake_sync_row["v"]) if last_intake_sync_row else "",
            },
        },
        "groups": groups_out,
        "leads": leads_out,
        "stageOptions": list(OPS_INTAKE_STAGES),
        "recentBroadcasts": b_rows[:12],
        "config": {
            "surveyUrl": str(c.get("surveyUrl") or "https://park-ai-intel.com/consultation"),
            "surveyIntervalDays": survey_interval,
            "hasAdminPassword": bool(str(c.get("surveyAdminPassword") or "").strip()),
            "repoKeyword": str(c.get("repoKeyword") or "zinan92/park-studio"),
        },
    }
