from __future__ import annotations

import json
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from bankmcp.models import Account, Organization, Transaction


class JsonRepository:
    """Reads organization.json / accounts.json / transactions.json from a local directory or s3://bucket/prefix.
    Only transactions.json is mandatory: accounts and organization are derived when missing."""

    def __init__(self, path: str, ttl: int = 60):
        self.path = path.rstrip("/")
        self.ttl = ttl
        self._cache: dict[str, tuple[float, Any]] = {}

    # -- io -----------------------------------------------------------------
    def _read_raw(self, name: str) -> Any | None:
        uri = f"{self.path}/{name}.json"
        if uri.startswith("s3://"):
            import boto3
            from botocore.exceptions import ClientError

            bucket, _, key = uri[5:].partition("/")
            try:
                body = boto3.client("s3").get_object(Bucket=bucket, Key=key)["Body"].read()
            except ClientError as exc:
                if exc.response["Error"]["Code"] in {"NoSuchKey", "404"}:
                    return None
                raise
            return json.loads(body)
        p = Path(uri)
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    def _get(self, name: str, parse: Callable[[Any], Any]) -> Any:
        hit = self._cache.get(name)
        if hit and time.time() - hit[0] < self.ttl:
            return hit[1]
        value = parse(self._read_raw(name))
        self._cache[name] = (time.time(), value)
        return value

    # -- Repository ---------------------------------------------------------
    def _all_transactions(self) -> list[Transaction]:
        def parse(raw: Any) -> list[Transaction]:
            if raw is None:
                raise FileNotFoundError(f"{self.path}/transactions.json not found")
            rows = raw["transactions"] if isinstance(raw, dict) else raw
            return sorted(
                (Transaction.model_validate(r) for r in rows), key=lambda t: (t.emitted_at, t.transaction_id)
            )

        return self._get("transactions", parse)

    def organization(self) -> Organization:
        def parse(raw: Any) -> Organization:
            if raw is None:
                return Organization(organization_id="org_uploaded", legal_name="Uploaded organization")
            return Organization.model_validate(raw)

        return self._get("organization", parse)

    def accounts(self) -> list[Account]:
        def parse(raw: Any) -> list[Account]:
            if raw is not None:
                rows = raw["accounts"] if isinstance(raw, dict) else raw
                return [Account.model_validate(r) for r in rows]
            net: dict[str, float] = {}
            for t in self._all_transactions():
                net[t.account_id] = net.get(t.account_id, 0.0) + (t.amount if t.side == "credit" else -t.amount)
            return [
                Account(account_id=a, name=a, balance=round(b, 2), main=(i == 0))
                for i, (a, b) in enumerate(sorted(net.items()))
            ]

        return self._get("accounts", parse)

    def transactions(
        self, account_id: str | None = None, start: datetime | None = None, end: datetime | None = None
    ) -> list[Transaction]:
        return [
            t
            for t in self._all_transactions()
            if (account_id is None or t.account_id == account_id)
            and (start is None or t.emitted_at >= start)
            and (end is None or t.emitted_at < end)
        ]

    def describe(self) -> str:
        return f"json:{self.path}"
