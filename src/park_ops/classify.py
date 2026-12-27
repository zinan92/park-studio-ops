"""评论与私信的意向分流、合规检查与建议回复。纯函数，不碰数据库和浏览器。"""
from __future__ import annotations

import re
from typing import Any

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


def extract_bio_tag(bio: str) -> str:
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
    bio_tag = extract_bio_tag(author_bio)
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


def is_generic_boilerplate(draft: str) -> bool:
    s = (draft or "").strip()
    if not s:
        return True
    return any(m in s for m in _BOILERPLATE_MARKERS)
