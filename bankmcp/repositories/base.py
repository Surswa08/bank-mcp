from __future__ import annotations

from datetime import datetime
from typing import Protocol

from bankmcp.models import Account, Organization, Transaction


class Repository(Protocol):
    """Everything above this line (services, API, MCP, UI) only talks to this interface,
    so swapping JSON <-> SQL <-> anything else never touches business logic."""

    def organization(self) -> Organization: ...

    def accounts(self) -> list[Account]: ...

    def transactions(
        self, account_id: str | None = None, start: datetime | None = None, end: datetime | None = None
    ) -> list[Transaction]:
        """Return transactions sorted by (emitted_at, transaction_id)."""
        ...

    def describe(self) -> str: ...
