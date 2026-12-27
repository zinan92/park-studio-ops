"""平台、粉丝群与问卷跟进阶段的固定清单。"""
from __future__ import annotations

from typing import Any

DOUYIN_COMMENT_URL = "https://creator.douyin.com/creator-micro/interactive/comment"

PLATFORMS: tuple[dict[str, str], ...] = (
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
        "commentUrl": DOUYIN_COMMENT_URL,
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
PLATFORM_MAP: dict[str, dict[str, str]] = {p["id"]: p for p in PLATFORMS}

GROUP_PLATFORMS: dict[str, dict[str, str]] = {
    "douyin": {"id": "douyin", "name": "抖音群", "openUrl": "https://creator.douyin.com/creator-micro/data/following/chat"},
    "xhs": {"id": "xhs", "name": "小红书群", "openUrl": "https://www.xiaohongshu.com/chat?channel_id=&channel_type=web_engagement_notification_page"},
    "channels": {"id": "channels", "name": "视频号群", "openUrl": "https://channels.weixin.qq.com/platform/private_msg"},
    "wechat": {"id": "wechat", "name": "微信付费群", "openUrl": ""},
}

INTAKE_STAGES: tuple[dict[str, Any], ...] = (
    {"id": "new", "label": "新提交 · 待加微信", "paid": False, "defaultAmount": 0},
    {"id": "wechat_added", "label": "已加微信沟通", "paid": False, "defaultAmount": 0},
    {"id": "paid_199", "label": "已进 ¥199 实战群", "paid": True, "defaultAmount": 199},
    {"id": "consult_booked", "label": "已成交 1v1 诊断", "paid": True, "defaultAmount": 1000},
    {"id": "coaching_closed", "label": "已成交深度陪跑", "paid": True, "defaultAmount": 20000},
    {"id": "archived", "label": "暂不匹配 / 归档", "paid": False, "defaultAmount": 0},
)
INTAKE_STAGE_MAP: dict[str, dict[str, Any]] = {s["id"]: s for s in INTAKE_STAGES}
