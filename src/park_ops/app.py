"""Park Studio OPS FastAPI 服务。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, cdp, config, db, engine

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(db_file: Path | None = None, *, auto_migrate: bool = True) -> FastAPI:
    conn = db.connect(db_file)
    if auto_migrate and db_file is None:
        try:
            db.migrate_from_park_studio(conn, only_if_empty=True)
        except Exception:
            pass

    app = FastAPI(title="Park Studio OPS", version=__version__)

    @app.get("/api/health")
    def api_health() -> dict[str, Any]:
        cfg = config.load_config()
        return {
            "ok": True,
            "version": __version__,
            "chrome": cdp.chrome_status(cfg),
        }

    @app.get("/api/bootstrap")
    def api_bootstrap(window: str = "7d") -> dict[str, Any]:
        cfg = config.load_config()
        safe_cfg = {k: v for k, v in cfg.items() if k != "surveyAdminPassword"}
        safe_cfg["hasSurveyAdminPassword"] = bool(str(cfg.get("surveyAdminPassword") or "").strip())
        logs = [dict(r) for r in conn.execute("SELECT * FROM ops_logs ORDER BY id DESC LIMIT 30").fetchall()]
        clients = [dict(r) for r in conn.execute("SELECT * FROM clients ORDER BY id DESC LIMIT 100").fetchall()]
        return {
            "ok": True,
            "version": __version__,
            "config": safe_cfg,
            "chrome": cdp.chrome_status(cfg),
            "hub": engine.build_ops_hub(conn, cfg),
            "funnel": engine.build_ops_funnel(conn, cfg, window=window),
            "clients": clients,
            "logs": logs,
        }

    @app.get("/api/hub")
    def api_hub() -> dict[str, Any]:
        cfg = config.load_config()
        return {"ok": True, **engine.build_ops_hub(conn, cfg)}

    @app.get("/api/funnel")
    def api_funnel(window: str = "7d") -> dict[str, Any]:
        cfg = config.load_config()
        return {"ok": True, **engine.build_ops_funnel(conn, cfg, window=window)}

    @app.post("/api/config")
    def api_save_config(req: dict[str, Any]) -> dict[str, Any]:
        allowed = {
            "owner", "chromePort", "chromeProfile", "newsletterFeedUrl",
            "newsletterFeedEnabled", "dailyPublicUrl", "surveyUrl",
            "surveyAdminOrigin", "surveyAdminPassword", "surveyIntervalDays", "repoKeyword",
        }
        patch = {k: v for k, v in (req or {}).items() if k in allowed}
        if "chromePort" in patch:
            patch["chromePort"] = int(patch["chromePort"] or 9333)
        if "surveyIntervalDays" in patch:
            patch["surveyIntervalDays"] = max(1, int(patch["surveyIntervalDays"] or 3))
        if patch.get("surveyAdminPassword") == "":
            patch.pop("surveyAdminPassword", None)
        cfg = config.save_config(patch)
        safe_cfg = {k: v for k, v in cfg.items() if k != "surveyAdminPassword"}
        safe_cfg["hasSurveyAdminPassword"] = bool(str(cfg.get("surveyAdminPassword") or "").strip())
        return {
            "ok": True,
            "config": safe_cfg,
            "chrome": cdp.chrome_status(cfg),
            "funnel": engine.build_ops_funnel(conn, cfg),
        }

    @app.post("/api/sync")
    async def api_sync(req: dict[str, Any] | None = None) -> dict[str, Any]:
        body = req or {}
        cfg = config.load_config()
        pid = str(body.get("platform") or "all").strip().lower()
        win = str(body.get("window") or "7d")
        try:
            if pid in ("", "all"):
                res = await engine.scan_all_ops_cdp(conn, cfg)
            else:
                res = await engine.scan_ops_platform_cdp(conn, pid, cfg)
            return {**res, "funnel": engine.build_ops_funnel(conn, cfg, window=win)}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(502, f"同步失败：{exc}") from exc

    @app.post("/api/item/mark-replied")
    def api_item_mark_replied(req: dict[str, Any]) -> dict[str, Any]:
        cfg = config.load_config()
        win = str(req.get("window") or "7d")
        try:
            res = engine.mark_ops_item_replied(
                conn,
                kind=str(req.get("kind") or "comment").lower(),
                platform=str(req.get("platform") or "douyin").lower(),
                container_id=str(req.get("containerId") or ""),
                item_id=str(req.get("itemId") or ""),
                text=str(req.get("text") or ""),
                template_key=str(req.get("templateKey") or "custom"),
                cfg=cfg,
            )
            return {**res, "funnel": engine.build_ops_funnel(conn, cfg, window=win)}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/item/status")
    def api_item_status(req: dict[str, Any]) -> dict[str, Any]:
        cfg = config.load_config()
        win = str(req.get("window") or "7d")
        res = engine.update_ops_item_status(
            conn,
            kind=str(req.get("kind") or "comment").lower(),
            platform=str(req.get("platform") or "douyin").lower(),
            container_id=str(req.get("containerId") or ""),
            item_id=str(req.get("itemId") or ""),
            status=str(req.get("status") or ""),
            draft_reply=req.get("draftReply") if isinstance(req.get("draftReply"), str) else None,
            cfg=cfg,
        )
        return {**res, "funnel": engine.build_ops_funnel(conn, cfg, window=win)}

    @app.post("/api/item/to-client")
    def api_item_to_client(req: dict[str, Any]) -> dict[str, Any]:
        cfg = config.load_config()
        try:
            return engine.convert_ops_item_to_client(
                conn,
                kind=str(req.get("kind") or "comment").lower(),
                platform=str(req.get("platform") or "douyin").lower(),
                container_id=str(req.get("containerId") or ""),
                item_id=str(req.get("itemId") or ""),
                amount=int(req.get("amount") or 0),
                cfg=cfg,
            )
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.post("/api/open-page")
    def api_open_page(req: dict[str, Any]) -> dict[str, Any]:
        cfg = config.load_config()
        pid = str(req.get("platform") or "douyin").strip().lower()
        kind = str(req.get("kind") or "comment").strip().lower()
        custom_url = str(req.get("url") or "").strip()
        spec = engine.OPS_PLATFORM_MAP.get(pid)
        if custom_url.startswith(("http://", "https://")):
            url = custom_url
        elif spec:
            url = spec["loginUrl"] if kind == "login" else (spec["dmUrl"] if kind == "dm" else spec["commentUrl"])
        else:
            raise HTTPException(400, f"未知平台：{pid}")
        try:
            res = cdp.open_tab(url, cfg, foreground=True)
            db.log_event(conn, spec["name"] if spec else pid, f"打开页面({kind})", url)
            conn.commit()
            return res
        except Exception as exc:
            raise HTTPException(502, f"打开专用 Chrome 失败：{exc}") from exc

    @app.post("/api/platforms/login-all")
    def api_login_all() -> dict[str, Any]:
        cfg = config.load_config()
        opened = []
        for spec in engine.OPS_PLATFORMS:
            cdp.open_tab(spec["loginUrl"], cfg, foreground=True)
            opened.append(spec["id"])
        return {"ok": True, "opened": opened, "chrome": cdp.chrome_status(cfg)}

    @app.post("/api/groups")
    def api_group_upsert(req: dict[str, Any]) -> dict[str, Any]:
        cfg = config.load_config()
        mc_raw = req.get("memberCount")
        mc = int(mc_raw) if mc_raw is not None and str(mc_raw).strip() != "" else None
        iv_raw = req.get("surveyIntervalDays")
        iv = int(iv_raw) if iv_raw is not None and str(iv_raw).strip() != "" else None
        de = req.get("dailyEnabled")
        try:
            grp = engine.upsert_ops_group(
                conn,
                platform=str(req.get("platform") or "douyin"),
                name=str(req.get("name") or ""),
                group_id=str(req.get("id") or ""),
                tier=str(req.get("tier") or "free_local"),
                member_count=mc,
                entry_hint=str(req.get("entryHint") or ""),
                daily_enabled=bool(de) if de is not None else None,
                survey_interval_days=iv,
            )
            win = str(req.get("window") or "7d")
            return {"ok": True, "group": grp, "funnel": engine.build_ops_funnel(conn, cfg, window=win)}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.delete("/api/groups/{group_id}")
    def api_group_delete(group_id: str, window: str = "7d") -> dict[str, Any]:
        cfg = config.load_config()
        deleted = engine.delete_ops_group(conn, group_id)
        return {"ok": deleted, "funnel": engine.build_ops_funnel(conn, cfg, window=window)}

    @app.post("/api/groups/sync-cdp")
    async def api_groups_sync_cdp(req: dict[str, Any] | None = None) -> dict[str, Any]:
        cfg = config.load_config()
        win = str((req or {}).get("window") or "7d")
        res = await engine.sync_ops_groups_cdp(conn, cfg)
        return {**res, "funnel": engine.build_ops_funnel(conn, cfg, window=win)}

    @app.post("/api/groups/broadcast")
    def api_groups_broadcast(req: dict[str, Any]) -> dict[str, Any]:
        cfg = config.load_config()
        gids = req.get("groupIds")
        res = engine.record_ops_broadcast(
            conn,
            kind=str(req.get("kind") or "daily"),
            group_ids=gids if isinstance(gids, list) else None,
            title=str(req.get("title") or ""),
            content=str(req.get("content") or ""),
        )
        win = str(req.get("window") or "7d")
        return {**res, "funnel": engine.build_ops_funnel(conn, cfg, window=win)}

    @app.post("/api/intake/sync")
    def api_intake_sync(req: dict[str, Any] | None = None) -> dict[str, Any]:
        body = req or {}
        cfg = config.load_config()
        res = engine.sync_consultation_intake(conn, cfg, password=str(body.get("password") or ""))
        win = str(body.get("window") or "7d")
        return {**res, "funnel": engine.build_ops_funnel(conn, cfg, window=win)}

    @app.post("/api/intake")
    def api_intake_upsert(req: dict[str, Any]) -> dict[str, Any]:
        cfg = config.load_config()
        topics_raw = req.get("topics")
        if isinstance(topics_raw, str):
            topics = [t.strip() for t in topics_raw.replace("，", ",").split(",") if t.strip()]
        elif isinstance(topics_raw, list):
            topics = [str(t).strip() for t in topics_raw if str(t).strip()]
        else:
            topics = []
        lead = engine.upsert_ops_intake_lead(
            conn,
            lead_id=str(req.get("id") or ""),
            source=str(req.get("source") or "manual"),
            name=str(req.get("name") or ""),
            wechat=str(req.get("wechat") or ""),
            topics=topics,
            message=str(req.get("message") or ""),
            budget_label=str(req.get("budgetLabel") or ""),
            service_mode=str(req.get("serviceMode") or "demand"),
            intent_tier=str(req.get("intentTier") or ""),
            platform=str(req.get("platform") or ""),
        )
        win = str(req.get("window") or "7d")
        return {"ok": True, "lead": lead, "funnel": engine.build_ops_funnel(conn, cfg, window=win)}

    @app.post("/api/intake/{lead_id}/stage")
    def api_intake_stage(lead_id: str, req: dict[str, Any]) -> dict[str, Any]:
        cfg = config.load_config()
        amt_raw = req.get("amount")
        amt = int(amt_raw) if amt_raw is not None and str(amt_raw).strip() != "" else None
        try:
            lead = engine.update_ops_intake_stage(
                conn,
                lead_id,
                stage=str(req.get("stage") or "new"),
                amount=amt,
            )
            win = str(req.get("window") or "7d")
            return {"ok": True, "lead": lead, "funnel": engine.build_ops_funnel(conn, cfg, window=win)}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/migrate-studio")
    def api_migrate_studio() -> dict[str, Any]:
        cfg = config.load_config()
        res = db.migrate_from_park_studio(conn, only_if_empty=False)
        return {
            **res,
            "hub": engine.build_ops_hub(conn, cfg),
            "funnel": engine.build_ops_funnel(conn, cfg),
        }

    @app.post("/api/cookies/export")
    async def api_cookies_export() -> dict[str, Any]:
        cfg = config.load_config()
        out = config.data_dir() / "cookies-export.json"
        return await cdp.export_cookies(out, cfg)

    @app.post("/api/cookies/import")
    async def api_cookies_import(req: dict[str, Any]) -> dict[str, Any]:
        cfg = config.load_config()
        p = str((req or {}).get("path") or "").strip()
        if not p:
            raise HTTPException(400, "请填写 Cookie JSON 文件路径")
        try:
            return await cdp.import_cookies(Path(p), cfg)
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from exc

    def _index_response() -> Any:
        idx = STATIC_DIR / "index.html"
        if idx.is_file():
            return FileResponse(idx)
        return HTMLResponse("<h1>Park Studio OPS</h1>")

    @app.get("/")
    def index_root() -> Any:
        return _index_response()

    @app.get("/ops")
    def index_ops_alias() -> Any:
        return _index_response()

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    return app
