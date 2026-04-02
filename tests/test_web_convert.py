"""Smoke tests for POST /api/web/convert (React SPA)."""
from pathlib import Path

import pytest

import app as app_module


@pytest.fixture
def client():
    app_module.app.config["TESTING"] = True
    return app_module.app.test_client()


def test_api_web_convert_ok(client):
    root = Path(__file__).resolve().parent.parent
    sample = root / "data" / "sample_ebom.csv"
    assert sample.is_file()
    with sample.open("rb") as f:
        r = client.post(
            "/api/web/convert",
            data={"ebom_file": (f, "sample_ebom.csv")},
            content_type="multipart/form-data",
        )
    assert r.status_code == 200, r.get_data(as_text=True)
    data = r.get_json()
    assert data["ok"] is True
    assert data.get("token")
    src = data.get("source_items")
    assert isinstance(src, list) and len(src) >= 1
    assert "item_code" in src[0]
    conv = data.get("conversion")
    assert isinstance(conv, dict)
    assert "mbom" in conv
    assert "status" in conv
    assert conv["mbom"].get("product_code")


def test_api_web_convert_no_file(client):
    r = client.post("/api/web/convert", data={})
    assert r.status_code == 400
    assert r.get_json()["ok"] is False
