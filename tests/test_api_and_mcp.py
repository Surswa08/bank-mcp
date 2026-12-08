import json

import pytest
from fastapi.testclient import TestClient

from bankmcp.api.main import create_app

MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


def rpc(client, method, params=None, headers=None):
    body = {"jsonrpc": "2.0", "id": 1, "method": method, **({"params": params} if params else {})}
    r = client.post("/mcp", json=body, headers={**MCP_HEADERS, **(headers or {})})
    return r


def test_rest_endpoints():
    with TestClient(create_app()) as c:
        assert c.get("/health").json()["status"] == "ok"
        assert len(c.get("/api/v1/accounts").json()) == 2
        meta = c.get("/api/v1/transactions", params={"per_page": 5, "side": "debit"}).json()["meta"]
        assert meta["per_page"] == 5
        assert c.get("/api/v1/transactions", params={"sort_by": "label:asc"}).status_code == 422
        assert c.get("/api/v1/fraud/transactions/txn_nope").status_code == 404
        assert c.get("/api/v1/cashflow/summary", params={"days": 7}).json()["period"]["days"] == 7


def test_mcp_tools_and_readonly():
    with TestClient(create_app()) as c:
        tools = rpc(c, "tools/list").json()["result"]["tools"]
        names = {t["name"] for t in tools}
        assert {"list_transactions", "scan_for_fraud", "get_cash_flow_summary", "forecast_cash_flow"} <= names
        assert all(t["annotations"]["readOnlyHint"] for t in tools)
        out = rpc(c, "tools/call", {"name": "list_transactions", "arguments": {"side": "credit", "per_page": 3}}).json()
        payload = json.loads(out["result"]["content"][0]["text"])
        assert len(payload["transactions"]) == 3 and payload["meta"]["next_page"] == 2


def test_security_middleware(monkeypatch):
    from bankmcp.config import get_settings

    monkeypatch.setenv("BANK_API_KEY", "k3y")
    monkeypatch.setenv("BANK_ORIGIN_VERIFY", "origin-secret")
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as c:
            origin = {"X-Origin-Verify": "origin-secret"}
            assert c.get("/health").status_code == 403  # bypassing CloudFront
            assert c.get("/health", headers=origin).status_code == 200  # health needs no key
            assert c.get("/api/v1/accounts", headers=origin).status_code == 401
            assert c.get("/api/v1/accounts", headers={**origin, "X-API-Key": "bad"}).status_code == 401
            assert c.get("/api/v1/accounts", headers={**origin, "X-API-Key": "k3y"}).status_code == 200
            assert c.get("/api/v1/accounts", headers={**origin, "Authorization": "Bearer k3y"}).status_code == 200
            assert rpc(c, "tools/list").status_code == 403
            assert rpc(c, "tools/list", headers={**origin, "X-API-Key": "k3y"}).status_code == 200
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_lambda_handler_survives_repeated_invocations():
    pytest.importorskip("mangum")
    from deploy.aws.lambda_handler import handler

    def event(path, method="GET", body=None):
        return {
            "version": "2.0", "rawPath": path, "rawQueryString": "", "headers": {"accept": "application/json, text/event-stream", "content-type": "application/json"},
            "requestContext": {"http": {"method": method, "path": path, "sourceIp": "1.2.3.4", "protocol": "HTTP/1.1"}, "stage": "$default"},
            "isBase64Encoded": False, "body": body,
        }  # fmt: skip

    for _ in range(2):  # 2nd call proves the per-invocation lifespan is safe on a warm container
        assert handler(event("/health"), None)["statusCode"] == 200
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        res = handler(event("/mcp", "POST", body), None)
        assert res["statusCode"] == 200 and "scan_for_fraud" in res["body"]
