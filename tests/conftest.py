import pytest

from park_ops import daily, db


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """测试不碰真实数据目录、浏览器和网络。"""
    monkeypatch.setenv("PARK_OPS_DATA", str(tmp_path / "ops"))
    monkeypatch.setenv("PARK_OPS_CHROME_PROFILE", str(tmp_path / "chrome"))
    monkeypatch.setenv("PARK_OPS_CHROME_PORT", "1")
    monkeypatch.setenv("PARK_STUDIO_DATA", str(tmp_path / "studio"))
    monkeypatch.setenv("PARK_OPS_TRUSTED_HOSTS", "testserver")
    monkeypatch.setenv("PARK_OPS_AUTOLINK", "0")
    monkeypatch.setattr(daily, "_fetch_rss_xml", lambda *a, **k: "")


@pytest.fixture
def conn():
    c = db.connect()
    yield c
    c.close()


@pytest.fixture
def client(conn):
    from fastapi.testclient import TestClient

    from park_ops.app import create_app

    return TestClient(create_app(auto_migrate=False))
