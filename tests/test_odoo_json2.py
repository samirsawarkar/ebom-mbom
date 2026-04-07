"""Odoo JSON-2 transport when ODOO_API_KEY is set."""
from unittest.mock import MagicMock, patch

import pytest

from ebom_to_mbom.odoo_client import OdooClient, OdooError


@patch("ebom_to_mbom.odoo_client.requests.post")
def test_json2_execute_kw_search_read(mock_post):
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.content = b'[{"id": 1, "name": "X"}]'
    mock_resp.json.return_value = [{"id": 1, "name": "X"}]
    mock_post.return_value = mock_resp

    c = OdooClient(
        url="https://demo.odoo.com",
        db="demo",
        user="",
        password="",
        api_key="test-api-key",
    )
    out = c.execute_kw(
        "product.product",
        "search_read",
        [[["name", "=", "Bolt"]]],
        {"fields": ["id", "name"], "limit": 1},
    )
    assert out == [{"id": 1, "name": "X"}]
    mock_post.assert_called_once()
    args, kwargs = mock_post.call_args
    assert args[0] == "https://demo.odoo.com/json/2/product.product/search_read"
    assert kwargs["headers"]["Authorization"] == "bearer test-api-key"
    assert kwargs["headers"]["X-Odoo-Database"] == "demo"
    body = kwargs["json"]
    assert body["domain"] == [["name", "=", "Bolt"]]
    assert body["fields"] == ["id", "name"]


@patch("ebom_to_mbom.odoo_client.requests.post")
def test_json2_execute_kw_create(mock_post):
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.content = b"99"
    mock_resp.json.return_value = 99
    mock_post.return_value = mock_resp

    c = OdooClient(
        url="https://demo.odoo.com",
        db="demo",
        user="",
        password="",
        api_key="k",
    )
    pid = c.execute_kw("product.product", "create", [{"name": "P", "type": "consu"}])
    assert pid == 99
    _args, kwargs = mock_post.call_args
    assert kwargs["json"] == {"vals": {"name": "P", "type": "consu"}}


@patch("ebom_to_mbom.odoo_client.requests.post")
def test_json2_http_error_message(mock_post):
    mock_resp = MagicMock()
    mock_resp.status_code = 401
    mock_resp.json.return_value = {"message": "Invalid apikey", "name": "Unauthorized"}
    mock_resp.text = ""
    mock_post.return_value = mock_resp

    c = OdooClient(url="https://x.odoo.com", db="d", user="", password="", api_key="bad")
    with pytest.raises(OdooError, match="Invalid apikey"):
        c.execute_kw("res.partner", "search_read", [[]], {"limit": 1})


def test_json2_requires_database():
    c = OdooClient(url="https://x.odoo.com", db="", user="", password="", api_key="k")
    with pytest.raises(OdooError, match="ODOO_DB"):
        c.execute_kw("res.partner", "search_read", [[]], {})
