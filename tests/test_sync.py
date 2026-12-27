"""平台同步：失败必须如实返回，一个平台失败不影响其他平台。"""
import asyncio

import httpx
import pytest

from park_ops import cdp, inbox, intake, platforms
from park_ops.cdp_tab import CaptchaBlocked, LoginExpired


@pytest.fixture
def scanners(monkeypatch):
    table = {}

    def install(**behaviour):
        for pid in ("xhs", "douyin", "channels", "x"):
            effect = behaviour.get(pid)

            async def scan(conn, cfg, result, effect=effect, pid=pid):
                if effect:
                    raise effect
                result.comments += inbox.upsert_comments(conn, pid, [{"comment_id": "1", "text": "怎么收费"}])

            table[pid] = scan
        monkeypatch.setattr(platforms, "SCANNERS", table)

    return install


def test_partial_failure_is_reported(client, scanners):
    scanners(douyin=RuntimeError("页面改版"), x=LoginExpired(), channels=CaptchaBlocked())
    body = client.post("/api/sync", json={"platform": "all"}).json()
    assert body["ok"] is False
    by = {r["platform"]: r for r in body["results"]}
    assert by["xhs"]["ok"] and by["xhs"]["commentsScanned"] == 1
    assert "页面改版" in by["douyin"]["error"] and by["x"]["authExpired"] and by["channels"]["blockedCaptcha"]
    plats = {p["id"]: p for p in body["hub"]["platforms"]}
    assert plats["x"]["loginState"] == "warn"
    assert plats["xhs"]["lastSyncAt"] and not plats["douyin"]["lastSyncAt"]


def test_total_failure_does_not_move_last_sync(client, scanners):
    scanners()
    client.post("/api/sync", json={"platform": "all"})
    scanners(**{p: RuntimeError("x") for p in ("xhs", "douyin", "channels", "x")})
    before = client.get("/api/hub").json()
    after = client.post("/api/sync", json={"platform": "all"}).json()
    assert after["ok"] is False
    assert after["hub"]["summary"]["lastSyncAt"] == before["summary"]["lastSyncAt"]
    assert all(p["lastSyncAt"] and p["lastSyncStatus"] == "warn" for p in after["hub"]["platforms"])


def test_chrome_not_starting_fails_every_platform_without_crashing(client, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("未在本机找到 Google Chrome")

    monkeypatch.setattr(cdp, "ensure_chrome", broken)
    r = client.post("/api/sync", json={"platform": "all"})
    assert r.status_code == 200 and r.json()["ok"] is False
    assert all("Google Chrome" in x["error"] for x in r.json()["results"])


def test_second_sync_is_rejected_while_running(conn, monkeypatch):
    async def slow(conn, cfg, result):
        await asyncio.sleep(0.2)

    monkeypatch.setattr(platforms, "SCANNERS", {"xhs": slow})

    async def both():
        first = asyncio.create_task(platforms.sync(conn, {}, "xhs"))
        await asyncio.sleep(0.05)
        with pytest.raises(platforms.SyncRunning):
            await platforms.sync(conn, {}, "xhs")
        return await first

    assert asyncio.run(both())["ok"] is True


def test_unknown_platform(client):
    assert client.post("/api/sync", json={"platform": "weibo"}).status_code == 400


def test_survey_reads_every_page_and_only_saves_a_working_password(conn, monkeypatch):
    from park_ops import config

    def handler(req):
        if req.url.path.endswith("/session"):
            return httpx.Response(200 if b"right" in req.content else 401, json={"error": "密码错误"})
        page = int(req.url.params["page"])
        return httpx.Response(200, json={"total": 5, "entries": [{"id": f"e{page}{i}", "name": "n"} for i in range(2 if page < 2 else 1)]})

    real = httpx.Client
    monkeypatch.setattr(intake.httpx, "Client", lambda **k: real(transport=httpx.MockTransport(handler), **k))
    cfg = config.load_config()
    assert "密码错误" in intake.sync_online(conn, cfg, password="wrong")["error"]
    assert config.load_config()["surveyAdminPassword"] == ""
    assert intake.sync_online(conn, cfg, password="right")["synced"] == 5
    assert config.load_config()["surveyAdminPassword"] == "right"
