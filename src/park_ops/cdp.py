"""专用 Chrome CDP 管理器（默认复用 ~/.park-studio/chrome-profile 或 ~/.park-ops/chrome-profile，端口 9333）。

只读采集 & 一键打开后台标签页，零闭源插件依赖；支持 Cookies 导出/导入供跨 Mac 迁移。
"""
from __future__ import annotations

import asyncio
import json
import os
import platform
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Any

import httpx
import websockets

from . import config


def find_chrome_binary() -> str | None:
    sys_name = platform.system()
    candidates: list[str] = []
    if sys_name == "Darwin":
        candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        ]
    elif sys_name == "Windows":
        local_app = os.environ.get("LOCALAPPDATA", "")
        prog_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        candidates = [
            str(Path(prog_files) / "Google/Chrome/Application/chrome.exe"),
            str(Path(local_app) / "Google/Chrome/Application/chrome.exe"),
        ]
    else:
        candidates = [
            shutil.which("google-chrome") or "",
            shutil.which("google-chrome-stable") or "",
            shutil.which("chromium") or "",
            shutil.which("chromium-browser") or "",
        ]
    for path in candidates:
        if path and Path(path).is_file():
            return path
    return shutil.which("google-chrome") or shutil.which("chromium")


def _port_of(cfg: dict[str, Any] | None = None) -> int:
    c = cfg or config.load_config()
    return int(c.get("chromePort") or 9333)


def profile_of(cfg: dict[str, Any] | None = None) -> Path:
    c = cfg or config.load_config()
    raw = str(c.get("chromeProfile") or config.default_chrome_profile())
    return Path(raw).expanduser()


def chrome_status(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """非侵入式探测专用 Chrome 是否在线（不自动拉起）。"""
    c = cfg or config.load_config()
    port = _port_of(c)
    profile = profile_of(c)
    binary = find_chrome_binary()
    shared_with_studio = ".park-studio" in str(profile)
    base = f"http://127.0.0.1:{port}"
    try:
        with httpx.Client(timeout=1.5, trust_env=False) as client:
            ver = client.get(f"{base}/json/version").json()
            tabs = client.get(f"{base}/json/list").json()
            page_tabs = [t for t in tabs if isinstance(t, dict) and t.get("type") == "page"]
            return {
                "online": True,
                "port": port,
                "profile": str(profile),
                "sharedWithStudio": shared_with_studio,
                "binary": binary,
                "browser": ver.get("Browser", "Chrome"),
                "ws_url": ver.get("webSocketDebuggerUrl", ""),
                "tabs": len(page_tabs),
            }
    except Exception:
        return {
            "online": False,
            "port": port,
            "profile": str(profile),
            "sharedWithStudio": shared_with_studio,
            "binary": binary,
            "browser": "",
            "ws_url": "",
            "tabs": 0,
        }


def _bring_to_front_macos(port: int) -> None:
    if platform.system() != "Darwin":
        return
    try:
        out = subprocess.check_output(
            ["lsof", "-ti", f"tcp:{port}", "-sTCP:LISTEN"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
        ).strip()
        pid = out.splitlines()[0].strip() if out else ""
        if pid.isdigit():
            subprocess.run(
                [
                    "osascript",
                    "-e",
                    f'tell application "System Events" to set frontmost of (first process whose unix id is {pid}) to true',
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
                check=False,
            )
    except Exception:
        pass


def ensure_chrome(cfg: dict[str, Any] | None = None, *, foreground: bool = False, timeout_s: float = 12.0) -> dict[str, Any]:
    """确保专用 Chrome 在调试端口上运行；若未启动则使用共享或独立 Profile 启动。"""
    c = cfg or config.load_config()
    st = chrome_status(c)
    if st["online"]:
        if foreground:
            _bring_to_front_macos(st["port"])
        return st

    binary = st.get("binary") or find_chrome_binary()
    if not binary:
        raise RuntimeError("未在本机找到 Google Chrome，请先安装 Chrome 浏览器")

    port = st["port"]
    profile = Path(st["profile"])
    profile.mkdir(parents=True, exist_ok=True)
    argv = [
        binary,
        f"--user-data-dir={profile}",
        f"--remote-debugging-port={port}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-backgrounding-occluded-windows",
        "--disable-renderer-backgrounding",
        "--disable-background-timer-throttling",
        "--window-size=1480,980",
    ]
    subprocess.Popen(
        argv,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        st2 = chrome_status(c)
        if st2["online"]:
            if foreground:
                _bring_to_front_macos(port)
            return st2
        time.sleep(0.35)
    raise RuntimeError(f"专用 Chrome 未能在 {int(timeout_s)} 秒内就绪（端口 {port}）")


def open_tab(url: str, cfg: dict[str, Any] | None = None, *, foreground: bool = True) -> dict[str, Any]:
    """在专用 Chrome 中打开一个前台标签页（供用户扫码登录、人工回复或进群）。"""
    c = cfg or config.load_config()
    st = ensure_chrome(c, foreground=foreground)
    port = int(st["port"])
    from urllib.parse import quote
    req = urllib.request.Request(f"http://127.0.0.1:{port}/json/new?{quote(url, safe=':/?&=%#-_~')}", method="PUT")
    tab = json.loads(urllib.request.urlopen(req, timeout=6).read().decode())
    tid = tab.get("id", "")
    if tid:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/json/activate/{tid}", timeout=3)
        except Exception:
            pass
    if foreground:
        _bring_to_front_macos(port)
    return {"ok": True, "url": url, "targetId": tid, "port": port}


def create_blank_tab(port: int) -> tuple[str, str]:
    req = urllib.request.Request(f"http://127.0.0.1:{port}/json/new?about:blank", method="PUT")
    tab = json.loads(urllib.request.urlopen(req, timeout=5).read().decode())
    return str(tab["id"]), str(tab["webSocketDebuggerUrl"])


def close_tab(port: int, tid: str) -> None:
    if not tid:
        return
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/json/close/{tid}", timeout=3)
    except Exception:
        pass


async def export_cookies(out_path: Path, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """通过临时页面会话 Network.getAllCookies 导出已解密 Cookies（兼容 Chrome 159+）。"""
    c = cfg or config.load_config()
    st = await asyncio.to_thread(ensure_chrome, c, foreground=False)
    port = int(st["port"])
    tid, ws_url = create_blank_tab(port)
    cookies: list[dict[str, Any]] = []
    try:
        async with websockets.connect(ws_url, max_size=32 * 1024 * 1024) as ws:
            await ws.send(json.dumps({"id": 1, "method": "Network.enable"}))
            await ws.send(json.dumps({"id": 2, "method": "Network.getAllCookies"}))
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=15.0))
                if msg.get("id") == 2:
                    cookies = (msg.get("result") or {}).get("cookies") or []
                    break
    finally:
        close_tab(port, tid)

    target = Path(out_path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": "park-studio/cookies/v1",
        "exported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(cookies),
        "cookies": cookies,
    }
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    domains = sorted({str(ck.get("domain") or "").lstrip(".") for ck in cookies if ck.get("domain")})
    return {"ok": True, "path": str(target), "count": len(cookies), "domainsCount": len(domains)}


async def import_cookies(in_path: Path, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """将导出的 Cookies JSON 注入本机专用 Chrome Profile。"""
    src = Path(in_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"找不到 Cookie 文件：{src}")
    raw = json.loads(src.read_text(encoding="utf-8"))
    raw_cookies = raw.get("cookies") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    if not isinstance(raw_cookies, list) or not raw_cookies:
        raise ValueError("Cookie 文件为空或格式不正确")

    allowed = {
        "name", "value", "domain", "path", "secure", "httpOnly",
        "sameSite", "expires", "priority", "sameParty", "sourceScheme", "sourcePort",
    }
    cleaned: list[dict[str, Any]] = []
    for ck in raw_cookies:
        if not isinstance(ck, dict) or not ck.get("name") or not ck.get("domain"):
            continue
        item = {k: ck[k] for k in allowed if k in ck and ck[k] is not None}
        if "expires" in item:
            try:
                exp = float(item["expires"])
                if exp <= 0:
                    item.pop("expires", None)
                else:
                    item["expires"] = exp
            except (TypeError, ValueError):
                item.pop("expires", None)
        cleaned.append(item)

    c = cfg or config.load_config()
    st = await asyncio.to_thread(ensure_chrome, c, foreground=False)
    port = int(st["port"])
    tid, ws_url = create_blank_tab(port)
    imported = 0
    failed = 0
    try:
        async with websockets.connect(ws_url, max_size=32 * 1024 * 1024) as ws:
            mid = 0

            async def send(m: str, p: dict[str, Any] | None = None) -> dict[str, Any]:
                nonlocal mid
                mid += 1
                i = mid
                await ws.send(json.dumps({"id": i, "method": m, "params": p or {}}))
                while True:
                    msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=15.0))
                    if msg.get("id") == i:
                        if "error" in msg:
                            raise RuntimeError(str(msg["error"]))
                        return msg.get("result", {})

            await send("Network.enable")
            for idx in range(0, len(cleaned), 80):
                chunk = cleaned[idx : idx + 80]
                try:
                    await send("Network.setCookies", {"cookies": chunk})
                    imported += len(chunk)
                except Exception:
                    for one in chunk:
                        try:
                            await send("Network.setCookies", {"cookies": [one]})
                            imported += 1
                        except Exception:
                            failed += 1
    finally:
        close_tab(port, tid)
    return {"ok": True, "path": str(src), "imported": imported, "failed": failed}
