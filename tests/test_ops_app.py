"""Park Studio OPS 端到端单元测试：收件箱分流、本地群快照、日报/问卷打卡、问卷变现推进、Park Studio 无损迁移。"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from park_ops import app as app_mod, db, engine


def test_ops_hub_and_full_funnel(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("PARK_OPS_DATA", str(tmp_path / "ops_data"))
    monkeypatch.setenv("PARK_OPS_CHROME_PROFILE", str(tmp_path / "chrome"))
    db_file = tmp_path / "ops_data" / "ops.db"
    client = TestClient(app_mod.create_app(db_file, auto_migrate=False))
    conn = db.connect(db_file)

    assert client.get("/").status_code == 200
    assert client.get("/ops").status_code == 200
    assert client.get("/api/health").json()["ok"] is True

    # 1. 写入评论与私信（验证高意向提取与垃圾折叠）
    engine.upsert_platform_comments(conn, "xhs", [
        {"work_id": "n1", "comment_id": "c1", "work_title": "12平台工作流", "author_name": "张总", "author_bio": "外贸工厂创始人", "text": "工作台怎么咨询1v1？"},
        {"work_id": "n1", "comment_id": "c2", "work_title": "12平台工作流", "author_name": "路人", "text": "不错"},
    ])
    engine.upsert_dm_messages(conn, "xhs", [
        {"thread_id": "t1", "message_id": "m1", "sender_name": "iEvan.7in", "text": "大佬求告知 github 名字"},
        {"thread_id": "t2", "message_id": "m2", "sender_name": "广告号", "text": "小红薯个人运营帮你起号代运营"},
    ])

    hub = client.get("/api/hub").json()
    assert hub["summary"]["totalAll"] == 4
    assert hub["summary"]["needsReplyTotal"] == 2
    by_author = {it["authorName"]: it for it in hub["items"]}
    assert "小红书粉丝群" in by_author["张总"]["draftReply"]
    assert "zinan92/park-studio" in by_author["iEvan.7in"]["draftReply"]

    # 标记回复 → 待回复减 1
    rm = client.post("/api/item/mark-replied", json={
        "kind": "dm", "platform": "xhs", "containerId": "t1", "itemId": "m1",
        "text": "iEvan.7in你好，开源地址搜 zinan92/park-studio，进我主页小红书粉丝群拿上手指南。",
    })
    assert rm.status_code == 200
    assert rm.json()["hub"]["summary"]["needsReplyTotal"] == 1

    # 2. 本地粉丝群 + 昨日快照 → 新增进群 +15
    rg = client.post("/api/groups", json={"platform": "douyin", "name": "Park的工作台群", "memberCount": 115})
    gid = rg.json()["group"]["id"]
    conn.execute(
        "INSERT OR REPLACE INTO ops_group_snapshots(group_id, day, member_count, recorded_at) VALUES (?,?,?,?)",
        (gid, engine._day_offset(1), 100, db.now_iso()),
    )
    conn.commit()
    f = client.get("/api/funnel?window=7d").json()
    assert f["stages"]["groups"]["localMembers"] == 115
    assert f["stages"]["groups"]["joinedDelta"] == 15

    # 3. 日报与问卷打卡
    rb = client.post("/api/groups/broadcast", json={"kind": "daily", "groupIds": [gid]})
    assert rb.json()["funnel"]["stages"]["cadence"]["dailyDone"] is True
    rs = client.post("/api/groups/broadcast", json={"kind": "survey", "groupIds": [gid]})
    assert rs.json()["funnel"]["stages"]["cadence"]["surveyDue"] is False

    # 4. 问卷线索与微信三层变现推进
    rl = client.post("/api/intake", json={
        "name": "李老板", "wechat": "li_boss88", "topics": ["创业"],
        "budgetLabel": "有，想约时间", "serviceMode": "consultation", "message": "想搭 AI 获客工作流",
    })
    lid = rl.json()["lead"]["id"]
    r_paid = client.post(f"/api/intake/{lid}/stage", json={"stage": "consult_booked", "amount": 2000})
    assert r_paid.json()["funnel"]["stages"]["intake"]["revenueTotal"] == 2000
    conn.close()


def test_migrate_from_park_studio_lossless(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("PARK_OPS_DATA", str(tmp_path / "ops_data"))
    # 造一个模拟的旧 studio.db
    studio_db = tmp_path / "studio.db"
    sc = sqlite3.connect(str(studio_db))
    sc.executescript("""
        CREATE TABLE comment_leads (
            platform TEXT, work_id TEXT, comment_id TEXT, work_title TEXT, author_name TEXT,
            author_bio TEXT, ip_label TEXT, lead_tier TEXT, text TEXT, digg_count INT,
            reply_count INT, comment_ts INT, intent TEXT, intent_tag TEXT, intent_score INT,
            status TEXT, draft_reply TEXT, template_key TEXT, replied_text TEXT, replied_at TEXT,
            client_id INT, collected_at TEXT, updated_at TEXT
        );
        INSERT INTO comment_leads VALUES (
            'xhs','w1','c1','笔记1','老王','创业者','上海','A','求工作台',2,0,1700000000,
            'high_intent','求清单/教程',86,'pending','','dm_guide','',NULL,NULL,'2026-12-26 10:00:00','2026-12-26 10:00:00'
        );
    """)
    sc.commit()
    sc.close()

    conn = db.connect(tmp_path / "ops_data" / "ops.db")
    res = db.migrate_from_park_studio(conn, studio_db=studio_db, only_if_empty=True)
    assert res["migrated"] is True
    assert res["counts"]["comment_leads"] == 1
    assert conn.execute("SELECT COUNT(*) FROM comment_leads").fetchone()[0] == 1
    conn.close()
