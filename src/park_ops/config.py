"""Park Studio OPS 本地配置管理（~/.park-ops/config.yaml）。

默认优先复用本机已有的 ~/.park-studio/chrome-profile 与 CDP :9333，
同一台 Mac 上无需二次扫码即可直接共享全部平台登录态；
若本机未安装过 Park Studio，则自动使用 ~/.park-ops/chrome-profile。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml


def data_dir() -> Path:
    raw = os.environ.get("PARK_OPS_DATA", "~/.park-ops")
    p = Path(raw).expanduser()
    p.mkdir(parents=True, exist_ok=True)
    return p


def default_chrome_profile() -> str:
    env_prof = os.environ.get("PARK_OPS_CHROME_PROFILE", "").strip()
    if env_prof:
        return env_prof
    shared = Path("~/.park-studio/chrome-profile").expanduser()
    if shared.is_dir():
        return "~/.park-studio/chrome-profile"
    return "~/.park-ops/chrome-profile"


def default_config() -> dict[str, Any]:
    return {
        "owner": "Park",
        "chromePort": int(os.environ.get("PARK_OPS_CHROME_PORT", "9333") or 9333),
        "chromeProfile": default_chrome_profile(),
        "newsletterFeedUrl": "https://park-ai-intel.com/newsletter/feed.xml",
        "newsletterFeedEnabled": True,
        "dailyPublicUrl": "https://park-ai-intel.com/newsletter/",
        "surveyUrl": "https://park-ai-intel.com/consultation",
        "surveyAdminOrigin": "https://park-ai-intel.com",
        "surveyAdminPassword": "",
        "surveyIntervalDays": 3,
        "studioUrl": "http://127.0.0.1:8792",  # Park Studio 地址；另一台 Mac 填它的局域网地址
        "studioToken": "",  # 留空时读取本机 ~/.park-studio/link-token
        "repoKeyword": "zinan92/park-studio",
        "theme": "auto",
    }


def config_path() -> Path:
    return data_dir() / "config.yaml"


def load_config() -> dict[str, Any]:
    base = default_config()
    p = config_path()
    if not p.is_file():
        return base
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        if isinstance(raw, dict):
            base.update({k: v for k, v in raw.items() if v is not None})
    except Exception:
        pass
    return base


SECRET_KEYS = ("surveyAdminPassword", "studioToken")


def public_config(cfg: dict[str, Any]) -> dict[str, Any]:
    """返回给前端的配置：不含密码与令牌，只说明是否已保存。"""
    out = {k: v for k, v in cfg.items() if k not in SECRET_KEYS}
    out["hasSurveyAdminPassword"] = bool(str(cfg.get("surveyAdminPassword") or "").strip())
    out["hasStudioToken"] = bool(str(cfg.get("studioToken") or "").strip())
    return out


def save_config(patch: dict[str, Any]) -> dict[str, Any]:
    cur = load_config()
    for k, v in (patch or {}).items():
        if v is not None:
            cur[k] = v
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(cur, allow_unicode=True, sort_keys=False), encoding="utf-8")
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    return cur
