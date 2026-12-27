"""采集结果与入库前的小工具。"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field


@dataclass
class Scan:
    """一次采集的累计结果。采集中途出错时，之前入库的数量仍然有效。"""

    platform: str
    comments: int = 0
    dms: int = 0
    auth_expired: bool = False
    captcha: bool = False
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not (self.auth_expired or self.captcha or self.errors)

    @property
    def message(self) -> str:
        if self.auth_expired:
            return "登录已过期，请重新扫码"
        if self.captcha:
            return "平台要求人工验证，已暂停"
        return "；".join(self.errors)[:200]


def short_id(*parts: str, size: int = 14) -> str:
    """平台没给编号时，用内容算一个稳定编号，重复采集不会重复入库。"""
    return hashlib.sha1(":".join(parts).encode()).hexdigest()[:size]
