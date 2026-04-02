"""Smoke tests for POST /api/web/preview."""
from pathlib import Path

import pytest

import app as app_module


@pytest.fixture
def client():
    app_module.app.config["TESTING"] = True
    return app_module.app.test_client()


def test_api_web_preview_updates_store(client):
    root = Path(__file__).resolve().parent.parent
    sample = root / "data" / "sample_ebom.csv"
    with sample.open("rb") as f:
        up = client.post(
            "/api/web/convert",
            data={"ebom_file": (f, "sample_ebom.csv")},
            content_type="multipart/form-data",
        )
    assert up.status_code == 200
    tok = up.get_json()["token"]
    items = up.get_json()["source_items"]
    items[0] = {**items[0], "description": "Edited desc for preview test"}
    r = client.post("/api/web/preview", json={"token": tok, "items": items})
    assert r.status_code == 200, r.get_data(as_text=True)
    data = r.get_json()
    assert data["ok"] is True
    assert "conversion" in data


def test_api_web_preview_requires_token(client):
    r = client.post("/api/web/preview", json={"items": [{"item_code": "X", "description": "a", "qty": 1, "unit": "pcs"}]})
    assert r.status_code == 400
