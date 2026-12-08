"""One interface, two transports. The Streamlit UI only talks to `BankClient`:

LocalClient - calls the service layer in-process (laptop, no server needed)
HttpClient  - calls the deployed REST API (CloudFront -> API Gateway -> Lambda) with the same method names
Switching = changing BANK_BACKEND_MODE / BANK_API_BASE_URL. No UI code changes."""
from __future__ import annotations

from typing import Any, Protocol

import httpx

from bankmcp.config import Settings, get_settings
from bankmcp.container import Services, build_services


class BankClient(Protocol):
    name: str

    def organization(self) -> dict: ...
    def accounts(self) -> list[dict]: ...
    def transactions(self, **params: Any) -> dict: ...
    def cashflow_summary(self, account_id: str | None = None, days: int = 30) -> dict: ...
    def cashflow_forecast(self, account_id: str | None = None, horizon_days: int = 30) -> dict: ...
    def recurring(self, account_id: str | None = None) -> list[dict]: ...
    def fraud_scan(self, account_id: str | None = None, days: int = 30, threshold: float | None = None, limit: int = 50) -> dict: ...
    def fraud_explain(self, transaction_id: str) -> dict: ...
    def fraud_model(self) -> dict: ...


class LocalClient:
    def __init__(self, services: Services):
        self.s = services
        self.name = f"local ({services.repo.describe()})"

    def organization(self): return self.s.repo.organization().model_dump()
    def accounts(self): return [a.model_dump() for a in self.s.repo.accounts()]
    def transactions(self, **p): return self.s.transactions.list(**p)
    def cashflow_summary(self, account_id=None, days=30): return self.s.cashflow.summary(account_id, days)
    def cashflow_forecast(self, account_id=None, horizon_days=30): return self.s.cashflow.forecast(account_id, horizon_days)
    def recurring(self, account_id=None): return self.s.cashflow.recurring(account_id)
    def fraud_scan(self, account_id=None, days=30, threshold=None, limit=50): return self.s.fraud.scan(account_id, days, threshold, limit)
    def fraud_explain(self, transaction_id): return self.s.fraud.explain(transaction_id)
    def fraud_model(self): return self.s.fraud.model_info()
    # fmt: skip


class HttpClient:
    def __init__(self, base_url: str, api_key: str | None = None, timeout: float = 30.0):
        headers = {"X-API-Key": api_key} if api_key else {}
        self.http = httpx.Client(base_url=base_url.rstrip("/"), headers=headers, timeout=timeout)
        self.name = f"remote ({base_url})"

    def _get(self, path: str, **params: Any) -> Any:
        r = self.http.get(path, params={k: v for k, v in params.items() if v is not None})
        r.raise_for_status()
        return r.json()

    def organization(self): return self._get("/api/v1/organization")
    def accounts(self): return self._get("/api/v1/accounts")
    def transactions(self, **p): return self._get("/api/v1/transactions", **p)
    def cashflow_summary(self, account_id=None, days=30): return self._get("/api/v1/cashflow/summary", account_id=account_id, days=days)
    def cashflow_forecast(self, account_id=None, horizon_days=30): return self._get("/api/v1/cashflow/forecast", account_id=account_id, horizon_days=horizon_days)
    def recurring(self, account_id=None): return self._get("/api/v1/cashflow/recurring", account_id=account_id)
    def fraud_scan(self, account_id=None, days=30, threshold=None, limit=50): return self._get("/api/v1/fraud/scan", account_id=account_id, days=days, threshold=threshold, limit=limit)
    def fraud_explain(self, transaction_id): return self._get(f"/api/v1/fraud/transactions/{transaction_id}")
    def fraud_model(self): return self._get("/api/v1/fraud/model")
    # fmt: skip


def make_client(settings: Settings | None = None, *, mode: str | None = None, services: Services | None = None,
                base_url: str | None = None, api_key: str | None = None) -> BankClient:  # fmt: skip
    s = settings or get_settings()
    if (mode or s.backend_mode) == "api":
        return HttpClient(base_url or s.api_base_url, api_key or s.api_key)
    return LocalClient(services or build_services(settings=s))
