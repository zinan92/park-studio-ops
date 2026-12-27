"""收件箱、群、问卷与漏斗的端到端行为。"""
import threading
import time

import pytest

from park_ops import db, groups, inbox
from park_ops.timeutil import day_offset

NOW = int(time.time())


def _comment(i, text="怎么收费", **kw):
    return {"work_id": "n1", "comment_id": f"c{i}", "work_title": "工作流", "author_name": f"用户{i}", "text": text,
            "comment_ts": NOW - i, **kw}


def _key(i, **kw):
    return {"kind": "comment", "platform": "xhs", "containerId": "n1", "itemId": f"c{i}", **kw}


def test_inbox_triage(client, conn):
    inbox.upsert_comments(conn, "xhs", [
        _comment(1, "工作台怎么咨询1v1？", author_name="张总", author_bio="外贸工厂创始人"), _comment(2, "不错", author_name="路人"),
    ])
    inbox.upsert_dms(conn, "xhs", [
        {"thread_id": "t1", "message_id": "m1", "sender_name": "iEvan.7in", "text": "大佬求告知 github 名字"},
        {"thread_id": "t2", "message_id": "m2", "sender_name": "广告号", "text": "小红薯个人运营帮你起号代运营"},
    ])
    hub = client.get("/api/hub").json()
    assert (hub["summary"]["totalAll"], hub["summary"]["needsReplyTotal"]) == (4, 2)
    drafts = {it["authorName"]: it["draftReply"] for it in hub["items"]}
    assert "小红书粉丝群" in drafts["张总"] and "zinan92/park-studio" in drafts["iEvan.7in"]


def test_counts_cover_everything_beyond_the_page(client, conn):
    inbox.upsert_comments(conn, "xhs", [_comment(i) for i in range(700)])
    inbox.upsert_comments(conn, "x", [_comment(1)])
    hub = client.get("/api/hub?limit=50").json()
    assert hub["summary"]["needsReplyTotal"] == 701
    assert client.get("/api/funnel?window=all").json()["stages"]["received"]["needsReply"] == 701
    # 一个平台再多也不会把别的平台挤出列表
    assert {it["platform"] for it in hub["items"]} == {"xhs", "x"} and len(hub["items"]) == 51


def test_inbox_and_funnel_agree_on_old_rows_without_tier(client, conn):
    inbox.upsert_comments(conn, "xhs", [_comment(1, "不错不错", author_bio="外贸工厂创始人")])
    conn.execute("UPDATE comment_leads SET lead_tier=''")
    conn.commit()
    a = client.get("/api/hub").json()["summary"]["needsReplyTotal"]
    assert a == client.get("/api/funnel?window=all").json()["stages"]["received"]["needsReply"] == 1


def test_mark_replied_returns_only_that_item(client, conn):
    inbox.upsert_comments(conn, "xhs", [_comment(i) for i in range(200)])
    r = client.post("/api/item/mark-replied", json=_key(1, text="已经聊过了"))
    body = r.json()
    assert body["item"]["repliedText"] == "已经聊过了" and body["summary"]["needsReplyTotal"] == 199
    assert "items" not in body and len(r.content) < 20_000


def test_replies_already_sent_are_recorded_with_a_warning(client, conn):
    inbox.upsert_comments(conn, "xhs", [_comment(1)])
    r = client.post("/api/item/mark-replied", json=_key(1, text="我微信发你了"))
    assert r.status_code == 200 and "微信" in r.json()["warnings"][0]


def test_unknown_item_is_404(client):
    for path, extra in (("mark-replied", {"text": "好"}), ("status", {"status": "ignored"}), ("draft", {"text": "x"}), ("to-client", {})):
        assert client.post(f"/api/item/{path}", json=_key(9, **extra)).status_code == 404


def test_edited_draft_survives_resync_even_if_it_looks_generated(client, conn):
    inbox.upsert_comments(conn, "xhs", [_comment(1)])
    mine = "张总你好，核心交付就两件事，我按你工厂的情况改过了"
    assert client.post("/api/item/draft", json=_key(1, text=mine)).json()["warnings"] == []
    inbox.upsert_comments(conn, "xhs", [_comment(1)])
    item = client.get("/api/hub").json()["items"][0]
    assert item["draftReply"] == mine
    client.post("/api/item/draft", json=_key(1, text=""))
    assert client.get("/api/hub").json()["items"][0]["draftReply"] != mine


def test_resync_keeps_first_seen_time_when_platform_gives_none(conn):
    row = {"work_id": "x_mentions", "comment_id": "1", "author_name": "a", "text": "hello there"}
    inbox.upsert_comments(conn, "x", [row])
    conn.execute("UPDATE comment_leads SET comment_ts=1000")
    inbox.upsert_comments(conn, "x", [row])
    assert conn.execute("SELECT comment_ts FROM comment_leads").fetchone()[0] == 1000


def test_group_growth_and_checkins(client, conn):
    gid = client.post("/api/groups", json={"platform": "douyin", "name": "工作台群", "memberCount": 115}).json()["group"]["id"]
    conn.execute("INSERT INTO ops_group_snapshots VALUES (?,?,?,?)", (gid, day_offset(1), 100, db.now_iso()))
    conn.commit()
    st = client.get("/api/funnel").json()["stages"]["groups"]
    assert (st["localMembers"], st["joinedDelta"]) == (115, 15)
    r = client.post("/api/groups/broadcast", json={"kind": "daily", "groupIds": [gid]}).json()
    assert r["funnel"]["stages"]["cadence"]["dailyDone"] is True
    r = client.post("/api/groups/broadcast", json={"kind": "survey", "groupIds": [gid]}).json()
    assert r["funnel"]["stages"]["cadence"]["surveyDue"] is False
    assert client.delete(f"/api/groups/{gid}").status_code == 200
    assert client.delete(f"/api/groups/{gid}").status_code == 404


def test_stage_sets_expected_amount_not_received(client, conn):
    lid = client.post("/api/intake", json={"name": "李老板", "wechat": "li"}).json()["lead"]["id"]
    money = client.post(f"/api/intake/{lid}/stage", json={"stage": "coaching_closed"}).json()["funnel"]["stages"]["intake"]
    assert (money["expectedTotal"], money["receivedCents"]) == (20000, 0)
    client.post(f"/api/intake/{lid}/stage", json={"stage": "archived"})
    assert conn.execute("SELECT stage FROM clients").fetchone()[0] == "已暂停"
    assert client.post(f"/api/intake/{lid}/stage", json={"stage": "bogus"}).status_code == 400


def test_concurrent_requests_do_not_fail_or_lose_writes(client, conn):
    inbox.upsert_comments(conn, "xhs", [_comment(i) for i in range(160)])
    bad = []

    def work(k):
        for i in range(k * 20, k * 20 + 20):
            for r in (client.get("/api/hub"), client.post("/api/item/mark-replied", json=_key(i, text="好的"))):
                if r.status_code != 200:
                    bad.append(r.text)

    threads = [threading.Thread(target=work, args=(k,)) for k in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert bad == []
    assert client.get("/api/hub").json()["summary"]["repliedCount"] == 160


def test_config_never_returns_secrets(client):
    r = client.post("/api/config", json={"surveyAdminPassword": "pw-1", "studioToken": "tok-1"})
    assert "pw-1" not in r.text and "tok-1" not in r.text
    assert r.json()["config"]["hasStudioToken"] is True
    client.post("/api/config", json={"surveyAdminPassword": "", "owner": "x"})
    assert client.get("/api/bootstrap").json()["config"]["hasSurveyAdminPassword"] is True
    client.post("/api/config", json={"surveyAdminPassword": None})
    assert client.get("/api/bootstrap").json()["config"]["hasSurveyAdminPassword"] is False


@pytest.mark.parametrize("headers", [{"Origin": "https://evil.example"}, {"Host": "evil.example"}, {"Sec-Fetch-Site": "cross-site"}])
def test_other_sites_are_refused(client, headers):
    assert client.get("/api/hub", headers=headers).status_code == 403
    assert client.post("/api/cookies/export", headers=headers).status_code == 403


def test_group_needs_a_name(conn):
    with pytest.raises(ValueError):
        groups.upsert_group(conn, platform="xhs", name=" ")
