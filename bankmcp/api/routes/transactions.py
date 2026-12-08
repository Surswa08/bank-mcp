from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from bankmcp.api.deps import services
from bankmcp.container import Services

router = APIRouter(prefix="/api/v1", tags=["transactions"])


@router.get("/transactions")
def list_transactions(
    account_id: str | None = None,
    side: Literal["credit", "debit"] | None = None,
    emitted_at_from: datetime | None = None,
    emitted_at_to: datetime | None = None,
    category: str | None = None,
    operation_type: str | None = None,
    min_amount: float | None = Query(None, ge=0),
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    sort_by: str = "emitted_at:desc",
    s: Services = Depends(services),
) -> dict:
    try:
        return s.transactions.list(account_id, side, emitted_at_from, emitted_at_to, category, operation_type,
                                   min_amount, page, per_page, sort_by)  # fmt: skip
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/categories")
def categories(account_id: str | None = None, s: Services = Depends(services)) -> list[dict]:
    return s.transactions.categories(account_id)
