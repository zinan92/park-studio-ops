"""Park Studio OPS 命令行入口（park-ops serve / sync / link / migrate / cookies）。"""
from __future__ import annotations

import argparse
import asyncio
import json
import socket
import sys
from pathlib import Path

import uvicorn

from . import app as app_mod, cdp, config, db, migrate, platforms, studio_link

DEFAULT_PORT = 8794  # Park Studio 用 8792，云端版用 8793


def _port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.6)
        return s.connect_ex(("127.0.0.1" if host == "0.0.0.0" else host, port)) == 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="park-ops", description="Park Studio OPS — 多平台运营中控")
    sub = parser.add_subparsers(dest="cmd")

    p_serve = sub.add_parser("serve", help="启动本地 OPS Web 控制台")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=DEFAULT_PORT)

    p_sync = sub.add_parser("sync", help="只读同步指定平台或全部 4 平台的评论与私信")
    p_sync.add_argument("--platform", default="all", choices=["all", "xhs", "douyin", "channels", "x"])

    sub.add_parser("migrate", help="从 ~/.park-studio/studio.db 无损导入历史运营数据")

    sub.add_parser("link", help="立即与 Park Studio 同步一次线索与实收")

    p_ck = sub.add_parser("cookies", help="导出或导入专用 Chrome Cookies（跨 Mac 迁移）")
    p_ck.add_argument("action", choices=["export", "import"])
    p_ck.add_argument("path", nargs="?", default=str(config.data_dir() / "cookies-export.json"))

    args = parser.parse_args()
    cmd = args.cmd or "serve"

    if cmd == "serve":
        host = getattr(args, "host", "127.0.0.1")
        port = getattr(args, "port", DEFAULT_PORT)
        if _port_in_use(host, port):
            print(f"端口 {port} 已被占用。可能已经启动过：http://{host}:{port}/ ；也可以用 --port 换一个端口。", file=sys.stderr)
            raise SystemExit(1)
        cfg = config.load_config()
        prof = cfg.get("chromeProfile")
        print(f"Park Studio OPS 已启动：http://{host}:{port}/  （Chrome Profile: {prof}）", flush=True)
        fastapi_app = app_mod.create_app()
        uvicorn.run(fastapi_app, host=host, port=port, log_level="warning")
        return

    if cmd == "sync":
        cfg = config.load_config()
        conn = db.connect()
        res = asyncio.run(platforms.sync(conn, cfg, args.platform))
        print(json.dumps(res, ensure_ascii=False, indent=2))
        raise SystemExit(0 if res["ok"] else 1)

    if cmd == "link":
        res = studio_link.sync(db.connect())
        if not res["configured"]:
            print("还没有连接令牌。请先在 Park Studio 那台电脑运行 park-studio link，再到 OPS 设置里填写。", file=sys.stderr)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        raise SystemExit(0 if res["ok"] else 1)

    if cmd == "migrate":
        conn = db.connect()
        res = migrate.run(conn)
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
