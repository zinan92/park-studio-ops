"""Park Studio OPS 命令行入口（park-ops serve / sync / migrate / cookies）。"""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

import uvicorn

from . import app as app_mod, cdp, config, db, engine


def main() -> None:
    parser = argparse.ArgumentParser(prog="park-ops", description="Park Studio OPS — 多平台运营中控")
    sub = parser.add_subparsers(dest="cmd")

    p_serve = sub.add_parser("serve", help="启动本地 OPS Web 控制台")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8792)

    p_sync = sub.add_parser("sync", help="只读同步指定平台或全部 4 平台的评论与私信")
    p_sync.add_argument("--platform", default="all", choices=["all", "xhs", "douyin", "channels", "x"])

    sub.add_parser("migrate", help="从 ~/.park-studio/studio.db 无损导入历史运营数据")

    p_ck = sub.add_parser("cookies", help="导出或导入专用 Chrome Cookies（跨 Mac 迁移）")
    p_ck.add_argument("action", choices=["export", "import"])
    p_ck.add_argument("path", nargs="?", default=str(config.data_dir() / "cookies-export.json"))

    args = parser.parse_args()
    cmd = args.cmd or "serve"

    if cmd == "serve":
        host = getattr(args, "host", "127.0.0.1")
        port = getattr(args, "port", 8792)
        cfg = config.load_config()
        prof = cfg.get("chromeProfile")
        print(f"Park Studio OPS 已启动：http://{host}:{port}/  （Chrome Profile: {prof}）", flush=True)
        fastapi_app = app_mod.create_app()
        uvicorn.run(fastapi_app, host=host, port=port, log_level="warning")
        return

    if cmd == "sync":
        cfg = config.load_config()
        conn = db.connect()
        if args.platform == "all":
            res = asyncio.run(engine.scan_all_ops_cdp(conn, cfg))
        else:
            res = asyncio.run(engine.scan_ops_platform_cdp(conn, args.platform, cfg))
        res.pop("hub", None)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return

    if cmd == "migrate":
        conn = db.connect()
        res = db.migrate_from_park_studio(conn, only_if_empty=False)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return

    if cmd == "cookies":
        cfg = config.load_config()
        p = Path(args.path)
        if args.action == "export":
            res = asyncio.run(cdp.export_cookies(p, cfg))
        else:
            res = asyncio.run(cdp.import_cookies(p, cfg))
        print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
