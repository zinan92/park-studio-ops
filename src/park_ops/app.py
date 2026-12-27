"""Park Studio OPS 本地服务。"""
from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, cdp, clients, config, db, funnel, groups, inbox, intake, migrate, platforms, security, studio_link
from .catalog import PLATFORM_MAP, PLATFORMS
from .chrome_lock import ChromeBusyError

STATIC_DIR = Path(__file__).resolve().parent / "static"
log = logging.getLogger("park_ops")


class ItemReq(BaseModel):
    kind: str = "comment"
    platform: str
    containerId: str
    itemId: str
    text: str = ""
    status: str = ""
    amount: int = 0
    window: str = "7d"

    @property
    def key(self) -> tuple[str, str, str, str]:
        return (self.kind, self.platform, self.containerId, self.itemId)


class SyncReq(BaseModel):
    platform: str = "all"
    window: str = "7d"


class OpenReq(BaseModel):
    platform: str
    kind: str = "comment"
    url: str = ""


class GroupReq(BaseModel):
    id: str = ""
    platform: str = "douyin"
    name: str = ""
    tier: str = "free_local"
    memberCount: int | None = Field(default=None, ge=0)
    entryHint: str = ""
    dailyEnabled: bool | None = None
    surveyIntervalDays: int | None = Field(default=None, ge=1)
    window: str = "7d"


class BroadcastReq(BaseModel):
    kind: str = "daily"
    groupIds: list[str] | None = None
    title: str = ""
    content: str = ""
    window: str = "7d"


class IntakeSyncReq(BaseModel):
    password: str = ""
    window: str = "7d"


class IntakeReq(BaseModel):
    id: str = ""
    source: str = "manual"
    name: str
    wechat: str = ""
    topics: list[str] = Field(default_factory=list)
    message: str = ""
    budgetLabel: str = ""
    serviceMode: str = "demand"
    intentTier: str = ""
    platform: str = ""
    window: str = "7d"


class StageReq(BaseModel):
    stage: str
    amount: int | None = Field(default=None, ge=0)
    window: str = "7d"


class WorkReq(BaseModel):
    platform: str = ""
    workId: str = ""
    workTitle: str = ""
    window: str = "7d"


class WindowReq(BaseModel):
    window: str = "7d"


class PathReq(BaseModel):
    path: str


class ConfigReq(BaseModel):
    """没有传的字段保持不变。密码与令牌传空串也保持不变，传 null 表示清除。"""

    owner: str | None = None
    chromePort: int | None = Field(default=None, ge=1024, le=65535)
    chromeProfile: str | None = None
    newsletterFeedUrl: str | None = None
    newsletterFeedEnabled: bool | None = None
    dailyPublicUrl: str | None = None
    surveyUrl: str | None = None
    surveyAdminOrigin: str | None = None
    surveyAdminPassword: str | None = None
    surveyIntervalDays: int | None = Field(default=None, ge=1)
    repoKeyword: str | None = None
    studioUrl: str | None = None
    studioToken: str | None = None

    def patch(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k in self.model_fields_set:
            v = getattr(self, k)
            if k in config.SECRET_KEYS:
                if v != "":
                    out[k] = v or ""
            elif v is not None:
                out[k] = v
        return out


class _FreshStatic(StaticFiles):
    """更新版本后浏览器要拿到新文件：每次先问一下是否有变化，没变时返回 304。"""

    def file_response(self, *args: Any, **kwargs: Any) -> Any:
        resp = super().file_response(*args, **kwargs)
        resp.headers["Cache-Control"] = "no-cache"
        return resp


def create_app(db_file: Path | None = None, *, auto_migrate: bool = True) -> FastAPI:
    conn: Any = db.ThreadLocalConnection(db_file)
    if auto_migrate and db_file is None:
        try:
            migrate.run(conn, auto=True)
        except Exception:
            log.exception("从 Park Studio 导入历史数据失败，可在设置里重试")
    ticker = studio_link.Ticker(conn)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if os.environ.get("PARK_OPS_AUTOLINK", "1") != "0":
            ticker.start()
        yield
        ticker.stop()

    app = FastAPI(title="Park Studio OPS", version=__version__, lifespan=lifespan)
    app.add_middleware(security.LocalOnlyMiddleware, trusted_env="PARK_OPS_TRUSTED_HOSTS")

    @app.exception_handler(db.NotFound)
    def not_found(_req: Request, exc: db.NotFound) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.exception_handler(ValueError)
    def bad_request(_req: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(ChromeBusyError)
    @app.exception_handler(platforms.SyncRunning)
    def busy(_req: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=409)

    def build_funnel(window: str) -> dict[str, Any]:
        return funnel.build(conn, config.load_config(), window=window)

    def hub(limit: int = inbox.DEFAULT_LIMIT) -> dict[str, Any]:
        return inbox.build_hub(conn, config.load_config(), limit=limit)

    def after_item(req: ItemReq, **extra: Any) -> dict[str, Any]:
        """处理一条之后只返回这一条与各处数字，不重发整个收件箱。"""
        return {
            "ok": True,
            "item": inbox.get_item(conn, config.load_config(), req.key),
            **inbox.counts(conn),
            "stages": build_funnel(req.window)["stages"],
            **extra,
        }

    def push_later(tasks: BackgroundTasks) -> None:
        tasks.add_task(studio_link.sync, conn)

    # ---------- 读取 ----------
    @app.get("/api/health")
    def api_health() -> dict[str, Any]:
        return {"ok": True, "app": "park-studio-ops", "version": __version__, "chrome": cdp.chrome_status()}

    @app.get("/api/bootstrap")
    def api_bootstrap(window: str = "7d") -> dict[str, Any]:
        cfg = config.load_config()
        return {
            "ok": True,
            "version": __version__,
            "config": config.public_config(cfg),
            "chrome": cdp.chrome_status(cfg),
            "hub": hub(),
            "funnel": build_funnel(window),
            "clients": clients.recent(conn),
            "studio": studio_link.state(conn, cfg),
            "works": studio_link.works(conn),
            "logs": [dict(r) for r in conn.execute("SELECT * FROM ops_logs ORDER BY id DESC LIMIT 30")],
        }

    @app.get("/api/hub")
    def api_hub(limit: int = inbox.DEFAULT_LIMIT) -> dict[str, Any]:
        return {"ok": True, **hub(max(1, min(limit, 2000)))}

    @app.get("/api/funnel")
    def api_funnel(window: str = "7d") -> dict[str, Any]:
        return {"ok": True, **build_funnel(window)}

    # ---------- 收件箱 ----------
    @app.post("/api/sync")
    async def api_sync(req: SyncReq, tasks: BackgroundTasks) -> dict[str, Any]:
        res = await platforms.sync(conn, config.load_config(), req.platform.strip().lower())
        push_later(tasks)
        return {**res, "hub": await asyncio.to_thread(hub), "funnel": await asyncio.to_thread(build_funnel, req.window)}

    @app.post("/api/item/draft")
    def api_item_draft(req: ItemReq) -> dict[str, Any]:
        return {"ok": True, "warnings": inbox.save_draft(conn, req.key, req.text)}

    @app.post("/api/item/mark-replied")
    def api_item_mark_replied(req: ItemReq) -> dict[str, Any]:
        warnings = inbox.mark_replied(conn, req.key, req.text)
        return after_item(req, warnings=warnings)

    @app.post("/api/item/status")
    def api_item_status(req: ItemReq) -> dict[str, Any]:
        inbox.set_status(conn, req.key, req.status)
        return after_item(req)

    @app.post("/api/item/to-client")
    def api_item_to_client(req: ItemReq, tasks: BackgroundTasks) -> dict[str, Any]:
        client_id = inbox.to_client(conn, req.key, req.amount)
        push_later(tasks)
        return after_item(req, clientId=client_id)

    # ---------- 专用 Chrome ----------
    @app.post("/api/open-page")
    def api_open_page(req: OpenReq) -> dict[str, Any]:
        spec = PLATFORM_MAP.get(req.platform)
        if req.url.startswith(("http://", "https://")):
            url = req.url
        elif spec:
            url = spec[{"login": "loginUrl", "dm": "dmUrl"}.get(req.kind, "commentUrl")]
        else:
            raise HTTPException(400, f"未知平台：{req.platform}")
        try:
            res = cdp.open_tab(url, foreground=True)
        except Exception as exc:
            raise HTTPException(502, f"打开专用 Chrome 失败：{exc}") from exc
        db.log_event(conn, spec["name"] if spec else req.platform, f"打开页面({req.kind})", url)
        conn.commit()
        return res

    @app.post("/api/platforms/login-all")
    def api_login_all() -> dict[str, Any]:
        try:
            for spec in PLATFORMS:
                cdp.open_tab(spec["loginUrl"], foreground=True)
        except Exception as exc:
            raise HTTPException(502, f"打开专用 Chrome 失败：{exc}") from exc
        return {"ok": True, "chrome": cdp.chrome_status()}

    @app.post("/api/cookies/export")
    async def api_cookies_export() -> dict[str, Any]:
        return await cdp.export_cookies(config.data_dir() / "cookies-export.json")

    @app.post("/api/cookies/import")
    async def api_cookies_import(req: PathReq) -> dict[str, Any]:
        try:
            return await cdp.import_cookies(Path(req.path))
        except FileNotFoundError as exc:
            raise HTTPException(400, str(exc)) from exc

    # ---------- 粉丝群 ----------
    @app.post("/api/groups")
    def api_group_upsert(req: GroupReq) -> dict[str, Any]:
        grp = groups.upsert_group(
            conn, platform=req.platform, name=req.name, group_id=req.id, tier=req.tier, member_count=req.memberCount,
            entry_hint=req.entryHint, daily_enabled=req.dailyEnabled, survey_interval_days=req.surveyIntervalDays,
        )
        return {"ok": True, "group": grp, "funnel": build_funnel(req.window)}

    @app.delete("/api/groups/{group_id}")
    def api_group_delete(group_id: str, window: str = "7d") -> dict[str, Any]:
        if not groups.delete_group(conn, group_id):
            raise HTTPException(404, "未找到该群")
        return {"ok": True, "funnel": build_funnel(window)}

    @app.post("/api/groups/sync-cdp")
    async def api_groups_sync(req: WindowReq) -> dict[str, Any]:
        try:
            res = await groups.discover(conn, config.load_config())
        except ChromeBusyError:
            raise
        except Exception as exc:
            raise HTTPException(502, f"读取群列表失败：{exc}") from exc
        return {**res, "funnel": await asyncio.to_thread(build_funnel, req.window)}

    @app.post("/api/groups/broadcast")
    def api_groups_broadcast(req: BroadcastReq) -> dict[str, Any]:
        res = groups.record_broadcast(conn, kind=req.kind, group_ids=req.groupIds, title=req.title, content=req.content)
        return {**res, "funnel": build_funnel(req.window)}

    # ---------- 需求问卷 ----------
    @app.post("/api/intake/sync")
    def api_intake_sync(req: IntakeSyncReq) -> dict[str, Any]:
        return {**intake.sync_online(conn, config.load_config(), password=req.password), "funnel": build_funnel(req.window)}

    @app.post("/api/intake")
    def api_intake_upsert(req: IntakeReq) -> dict[str, Any]:
        lead = intake.upsert_lead(
            conn, lead_id=req.id, source=req.source, name=req.name, wechat=req.wechat, topics=req.topics,
            message=req.message, budget_label=req.budgetLabel, service_mode=req.serviceMode, intent_tier=req.intentTier,
            platform=req.platform,
        )
        return {"ok": True, "lead": lead, "funnel": build_funnel(req.window)}

    @app.post("/api/intake/{lead_id}/stage")
    def api_intake_stage(lead_id: str, req: StageReq, tasks: BackgroundTasks) -> dict[str, Any]:
        lead = intake.update_stage(conn, lead_id, stage=req.stage, amount=req.amount)
        push_later(tasks)
        return {"ok": True, "lead": lead, "funnel": build_funnel(req.window)}

    @app.post("/api/intake/{lead_id}/work")
    def api_intake_work(lead_id: str, req: WorkReq, tasks: BackgroundTasks) -> dict[str, Any]:
        intake.set_work(conn, lead_id, platform=req.platform, work_id=req.workId, work_title=req.workTitle)
        push_later(tasks)
        return {"ok": True, "funnel": build_funnel(req.window)}

    # ---------- 设置与 Park Studio ----------
    @app.post("/api/config")
    def api_save_config(req: ConfigReq, tasks: BackgroundTasks) -> dict[str, Any]:
        cfg = config.save_config(req.patch())
        push_later(tasks)
        return {"ok": True, "config": config.public_config(cfg), "chrome": cdp.chrome_status(cfg), "funnel": build_funnel("7d")}

    @app.post("/api/studio/sync")
    def api_studio_sync(req: WindowReq) -> dict[str, Any]:
        st = studio_link.sync(conn)
        return {"studio": st, "works": studio_link.works(conn), "funnel": build_funnel(req.window)}

    @app.post("/api/migrate-studio")
    def api_migrate_studio(req: WindowReq) -> dict[str, Any]:
        return {**migrate.run(conn), "hub": hub(), "funnel": build_funnel(req.window)}

    # ---------- 页面 ----------
    @app.get("/")
    @app.get("/ops")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-store"})

    app.mount("/static", _FreshStatic(directory=str(STATIC_DIR)), name="static")
    return app
