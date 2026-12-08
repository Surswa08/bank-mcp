from __future__ import annotations

from datetime import datetime

from bankmcp.models import Transaction, naive_utc
from bankmcp.repositories.base import Repository

SORT_FIELDS = {"emitted_at", "amount"}


def _public(t: Transaction) -> dict:
    # the ground-truth fraud label never leaves the service layer
    return t.model_dump(mode="json", exclude={"is_fraud"})


class TransactionService:
    def __init__(self, repo: Repository):
        self.repo = repo

    def list(
        self,
        account_id: str | None = None,
        side: str | None = None,
        emitted_at_from: datetime | None = None,
        emitted_at_to: datetime | None = None,
        category: str | None = None,
        operation_type: str | None = None,
        min_amount: float | None = None,
        page: int = 1,
        per_page: int = 25,
        sort_by: str = "emitted_at:desc",
    ) -> dict:
        """Pagination: {transactions, meta:{current_page, next_page, prev_page, total_pages, total_count, per_page}}."""
        start = naive_utc(emitted_at_from) if emitted_at_from else None
        end = naive_utc(emitted_at_to) if emitted_at_to else None
        rows = [
            t
            for t in self.repo.transactions(account_id, start, end)
            if (side is None or t.side == side)
            and (category is None or t.category == category)
            and (operation_type is None or t.operation_type == operation_type)
            and (min_amount is None or t.amount >= min_amount)
        ]
        field, _, direction = sort_by.partition(":")
        if field not in SORT_FIELDS:
            raise ValueError(f"sort_by must be one of {sorted(SORT_FIELDS)} with :asc|:desc")
        rows.sort(key=lambda t: getattr(t, field), reverse=(direction or "desc") == "desc")

        per_page = max(1, min(per_page, 100))
        page = max(1, page)
        total = len(rows)
        pages = max(1, -(-total // per_page))
        chunk = rows[(page - 1) * per_page : page * per_page]
        return {
            "transactions": [_public(t) for t in chunk],
            "meta": {
                "current_page": page,
                "next_page": page + 1 if page < pages else None,
                "prev_page": page - 1 if page > 1 else None,
                "total_pages": pages,
                "total_count": total,
                "per_page": per_page,
            },
        }

    def categories(self, account_id: str | None = None) -> list[dict]:
        out: dict[tuple[str, str], dict] = {}
        for t in self.repo.transactions(account_id):
            key = (t.category or "uncategorized", t.side)
            e = out.setdefault(key, {"name": key[0], "side": key[1], "count": 0, "total": 0.0})
            e["count"] += 1
            e["total"] = round(e["total"] + t.amount, 2)
        return sorted(out.values(), key=lambda e: (e["side"], -e["total"]))
