"""专用 Chrome 里的一个临时标签页。各平台采集共用，负责互斥锁、连接、取数与收尾。"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Callable

import websockets

from . import cdp, chrome_lock

_CAPTCHA = re.compile(r"请完成下列验证|安全验证|滑动拼图|captcha", re.I)


class LoginExpired(RuntimeError):
    """平台登录已失效。"""


class CaptchaBlocked(RuntimeError):
    """平台要求人工验证。"""


class Tab:
    """capture(url, status, mime) 返回 True 的 JSON 响应会收进 bodies。"""

    def __init__(self, cfg: dict[str, Any], *, capture: Callable[[str, int, str], bool] | None = None) -> None:
        self.cfg = cfg
        self.capture = capture
        self.bodies: list[dict[str, Any]] = []
        self._seq = 0
        self._futures: dict[int, asyncio.Future[Any]] = {}
        self._pending: set[str] = set()
        self._tasks: set[asyncio.Task[Any]] = set()
        self._ws: Any = None
        self._target = ""
        self._port = 0

    async def __aenter__(self) -> "Tab":
        self._lease = chrome_lock.hold(cdp.profile_of(self.cfg), other="Park Studio", wait_s=20.0)
        await self._lease.__aenter__()
        try:
            # 启动 Chrome 与建标签页都是阻塞调用，放到线程里，避免整个控制台卡住。
            st = await asyncio.to_thread(cdp.ensure_chrome, self.cfg, foreground=False)
            self._port = int(st["port"])
            self._target, ws_url = await asyncio.to_thread(cdp.create_blank_tab, self._port)
            self._ws = await websockets.connect(ws_url, max_size=32 * 1024 * 1024)
            self._spawn(self._read())
            await self.send("Page.enable")
            await self.send("Runtime.enable")
            if self.capture:
                await self.send("Network.enable")
            await self.send("Page.bringToFront")
            return self
        except BaseException:
            await self._close()
            raise

    async def __aexit__(self, *_exc: Any) -> None:
        await self._close()

    async def _close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        try:
            if self._ws is not None:
                await self._ws.close()
            if self._target:
                await asyncio.to_thread(cdp.close_tab, self._port, self._target)
        finally:
            await self._lease.__aexit__(None, None, None)

    def _spawn(self, coro: Any) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._seq += 1
        fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._futures[self._seq] = fut
        await self._ws.send(json.dumps({"id": self._seq, "method": method, "params": params or {}}))
        return await asyncio.wait_for(fut, timeout=20.0)

    async def _read(self) -> None:
        try:
            async for raw in self._ws:
                msg = json.loads(raw)
                if "id" in msg:
                    fut = self._futures.pop(msg["id"], None)
                    if fut and not fut.done():
                        if "error" in msg:
                            fut.set_exception(RuntimeError(str(msg["error"])))
                        else:
                            fut.set_result(msg.get("result", {}))
                elif self.capture:
                    self._on_network(msg.get("method", ""), msg.get("params", {}))
        finally:
            for fut in self._futures.values():
                if not fut.done():
                    fut.set_exception(RuntimeError("与专用 Chrome 的连接已断开"))

    def _on_network(self, method: str, params: dict[str, Any]) -> None:
        rid = str(params.get("requestId") or "")
        if method == "Network.responseReceived":
            r = params.get("response") or {}
            if self.capture(str(r.get("url") or "").lower(), int(r.get("status") or 0), str(r.get("mimeType") or "").lower()):
                self._pending.add(rid)
        elif method == "Network.loadingFinished" and rid in self._pending:
            self._pending.discard(rid)
            self._spawn(self._grab(rid))

    async def _grab(self, rid: str) -> None:
        try:
            body = str((await self.send("Network.getResponseBody", {"requestId": rid})).get("body") or "").strip()
            if body.startswith("{"):
                self.bodies.append(json.loads(body))
        except (RuntimeError, ValueError, asyncio.TimeoutError):
            pass  # 单个响应取不到不影响其余数据

    async def ev(self, expression: str) -> Any:
        r = await self.send("Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True})
        if r.get("exceptionDetails"):
            raise RuntimeError("页面脚本执行失败，平台可能改版了")
        return (r.get("result") or {}).get("value")

    async def goto(self, url: str) -> None:
        res = await self.send("Page.navigate", {"url": url})
        # 单页应用跳转时可能返回 net::ERR_ABORTED，并不代表失败
        error = str(res.get("errorText") or "")
        if error and "ERR_ABORTED" not in error:
            raise RuntimeError(f"页面打不开（{error}）")

    async def check_access(self, login_hints: tuple[str, ...]) -> None:
        href = str(await self.ev("location.href") or "").lower()
        if any(h in href for h in login_hints):
            raise LoginExpired
        if _CAPTCHA.search(str(await self.ev("(document.body && document.body.innerText || '').slice(0, 900)") or "")):
            raise CaptchaBlocked
