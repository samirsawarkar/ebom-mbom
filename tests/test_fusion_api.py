"""Smoke tests for POST /api/fusion/push-ebom (Fusion add-in integration)."""
from unittest.mock import patch

import pytest

import app as app_module


@pytest.fixture
def client():
    app_module.app.config["TESTING"] = True
    return app_module.app.test_client()


def test_fusion_push_ebom_ok(client):
    fake_result = object()
    with patch.object(app_module.convertor, "convert_from_items", return_value=fake_result) as cfi:
        with patch.object(
            app_module.convertor,
            "push_to_odoo",
            return_value={"product": {"id": 1, "bom_id": 2, "name": "P"}, "assemblies": []},
        ) as pto:
            body = {
                "items": [
                    {
                        "item_code": "RM-001",
                        "description": "Steel",
                        "qty": 10,
                        "unit": "kg",
                        "category": "mechanical",
                    }
                ]
            }
            r = client.post("/api/fusion/push-ebom", json=body)
            assert r.status_code == 200, r.get_data(as_text=True)
            data = r.get_json()
            assert data["ok"] is True
            assert data["summary"]["product"]["id"] == 1
            cfi.assert_called_once()
            args, _ = cfi.call_args
            assert args[0] == body["items"]
            pto.assert_called_once_with(fake_result)


def test_fusion_push_requires_items_array(client):
    r = client.post("/api/fusion/push-ebom", json={"not_items": []})
    assert r.status_code == 400


def test_fusion_push_unauthorized_when_token_set(client, monkeypatch):
    monkeypatch.setenv("FUSION_API_TOKEN", "expected-secret")
    body = {
        "items": [
            {
                "item_code": "RM-001",
                "description": "Steel",
                "qty": 10,
                "unit": "kg",
                "category": "mechanical",
            }
        ]
    }
    r = client.post("/api/fusion/push-ebom", json=body)
    assert r.status_code == 401
    fake_result = object()
    with patch.object(app_module.convertor, "convert_from_items", return_value=fake_result):
        with patch.object(
            app_module.convertor,
            "push_to_odoo",
            return_value={"product": {"id": 1}, "assemblies": []},
        ):
            r2 = client.post(
                "/api/fusion/push-ebom",
                json=body,
                headers={"X-Fusion-Token": "expected-secret"},
            )
    assert r2.status_code == 200


def test_fusion_push_value_error_400(client):
    with patch.object(
        app_module.convertor,
        "convert_from_items",
        side_effect=ValueError("bad row"),
    ):
        r = client.post(
            "/api/fusion/push-ebom",
            json={"items": [{"item_code": "x", "description": "y", "qty": 1, "unit": "pcs"}]},
        )
        assert r.status_code == 400
        assert "bad row" in r.get_json()["error"]
