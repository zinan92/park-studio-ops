"""从 Park Studio 导入历史数据，以及与它同步线索。"""
import json
import sqlite3

import httpx
import pytest

from park_ops import db, inbox, intake, migrate, studio_link

T = "2026-12-01 10:00:00"


@pytest.fixture
def studio(tmp_path):
    path = tmp_path / "old.db"
    c = sqlite3.connect(path)
    c.executescript(db.SCHEMA_SQL)
    for i, name in ((7, "老客A"), (9, "老客B")):
        c.execute("INSERT INTO clients(id,name,created_at) VALUES (?,?,?)", (i, name, T))
    c.execute(
        """INSERT INTO comment_leads(platform,work_id,comment_id,work_title,author_name,text,status,client_id,collected_at,updated_at)
           VALUES ('douyin','w1','c1','作品','老客B','多少钱','converted',9,?,?)""", (T, T))
    c.execute("INSERT INTO ops_group_broadcasts(group_id,kind,day,sent_at) VALUES ('g','daily','2026-12-01',?)", (T,))
    c.commit()
    c.close()
    return path


def _links(conn):
    return conn.execute("SELECT c.name, c.work_id, c.comment_id FROM comment_leads l JOIN clients c ON c.id=l.client_id").fetchall()


def test_import_keeps_links_and_is_repeatable(conn, studio):
    for _ in range(3):
        assert migrate.run(conn, studio)["ok"]
    assert conn.execute("SELECT COUNT(*) FROM clients").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM ops_group_broadcasts").fetchone()[0] == 1
    assert [tuple(r) for r in _links(conn)] == [("老客B", "w1", "c1")]


def test_repairs_databases_imported_by_the_first_version(conn, studio):
    """第一版导入：客户换了编号、评论仍写旧编号，而且客户被导入了两遍。"""
    for _ in range(2):
        for name in ("老客A", "老客B"):
            conn.execute("INSERT INTO clients(uid,name,created_at) VALUES (?,?,?)", (db.new_uid(), name, T))
    conn.execute("UPDATE clients SET note='我写的备注' WHERE id=4")  # 使用者改过第二份「老客B」
    conn.execute(
        """INSERT INTO comment_leads(platform,work_id,comment_id,author_name,text,status,client_id,collected_at,updated_at)
           VALUES ('douyin','w1','c1','老客B','多少钱','converted',9,?,?)""", (T, T))
    conn.execute("INSERT INTO kv VALUES ('migrated_from_park_studio', ?)", (T,))
    conn.commit()
    res = migrate.run(conn, studio, auto=True)
    assert res["counts"]["duplicatesRemoved"] == 2 and res["counts"]["linksRepaired"] == 1
    assert [r["name"] for r in conn.execute("SELECT name FROM clients ORDER BY name")] == ["老客A", "老客B"]
    assert conn.execute("SELECT note FROM clients WHERE name='老客B'").fetchone()[0] == "我写的备注"
    assert _links(conn)[0]["name"] == "老客B"
    # 改动前留了备份，且不会再跑第二次
    assert sqlite3.connect(res["backup"]).execute("SELECT COUNT(*) FROM clients").fetchone()[0] == 4
    assert migrate.run(conn, studio, auto=True)["migrated"] is False


def test_auto_import_skips_when_there_is_already_data(conn, studio):
    inbox.upsert_comments(conn, "x", [{"comment_id": "1", "text": "hi there"}])
    assert migrate.run(conn, studio, auto=True)["migrated"] is False


def _server(seen, status=200, cents=19900):
    def handler(req):
        seen.append((req.method, req.url.path, req.headers["authorization"], json.loads(req.content or b"null")))
        if status != 200:
            return httpx.Response(status)
        if req.method == "GET":
            return httpx.Response(200, json={"works": [{"platform": "xhs", "workId": "n1", "title": "作品", "day": ""}]})
        leads = json.loads(req.content)["leads"]
        return httpx.Response(200, json={"leads": [{"uid": x["uid"], "receivedCents": cents, "consultations": 1} for x in leads]})

    return httpx.MockTransport(handler)


CFG = {"studioUrl": "http://studio", "studioToken": "tok"}


def test_leads_go_out_with_attribution_and_money_comes_back(client, conn):
    inbox.upsert_comments(conn, "xhs", [
        {"work_id": "n1", "comment_id": "c1", "work_title": "作品", "author_name": "张总", "text": "怎么收费"},
        {"work_id": "n1", "comment_id": "c2", "author_name": "李总", "text": "多少钱"},
    ])
    inbox.to_client(conn, ("comment", "xhs", "n1", "c1"))
    seen = []
    st = studio_link.sync(conn, CFG, transport=_server(seen))
    assert st["ok"] and st["clients"] == 1
    _, path, auth, body = seen[0]
    assert (path, auth) == ("/api/link/v1/leads", "Bearer tok")
    lead = body["leads"][0]
    assert (lead["platform"], lead["workId"], lead["commentId"]) == ("xhs", "n1", "c1")
    assert [c["commentId"] for c in body["signals"]["candidates"]] == ["c2"]
    assert client.get("/api/funnel").json()["stages"]["intake"]["receivedCents"] == 19900
    assert studio_link.works(conn)[0]["workId"] == "n1"


def test_placeholder_work_is_not_used_for_attribution(conn):
    inbox.upsert_comments(conn, "x", [{"work_id": "x_mentions", "comment_id": "1", "text": "how much?"}])
    inbox.to_client(conn, ("comment", "x", "x_mentions", "1"))
    assert conn.execute("SELECT work_id FROM clients").fetchone()[0] == ""


def test_survey_lead_carries_its_source_work(conn):
    lid = intake.upsert_lead(conn, name="王总")["id"]
    intake.set_work(conn, lid, platform="xhs", work_id="n1", work_title="作品")
    intake.update_stage(conn, lid, stage="wechat_added")
    row = conn.execute("SELECT stage, platform, work_id FROM clients").fetchone()
    assert tuple(row) == ("已加微信", "xhs", "n1")


def test_failure_keeps_previous_money_and_says_why(conn):
    inbox.upsert_comments(conn, "xhs", [{"comment_id": "1", "text": "怎么收费"}])
    inbox.to_client(conn, ("comment", "xhs", "xhs", "1"))
    ok = studio_link.sync(conn, CFG, transport=_server([]))
    bad = studio_link.sync(conn, CFG, transport=_server([], status=401))
    assert bad["ok"] is False and "令牌" in bad["error"] and bad["at"] == ok["at"]
    assert conn.execute("SELECT received_cents FROM clients").fetchone()[0] == 19900


def test_not_configured_makes_no_request(conn):
    assert studio_link.sync(conn, {"studioUrl": "http://studio"})["configured"] is False


def test_token_is_read_from_studio_on_the_same_mac(conn, tmp_path):
    (tmp_path / "studio").mkdir(exist_ok=True)
    (tmp_path / "studio" / "link-token").write_text("local-tok\n")
    seen = []
    studio_link.sync(conn, {"studioUrl": "http://studio"}, transport=_server(seen))
    assert seen[0][2] == "Bearer local-tok"
