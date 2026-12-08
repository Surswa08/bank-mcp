from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from bankmcp.api.deps import services
from bankmcp.container import Services

router = APIRouter(prefix="/api/v1/cashflow", tags=["cashflow"])


@router.get("/summary")
def summary(account_id: str | None = None, days: int = Query(30, ge=1, le=365), s: Services = Depends(services)) -> dict:
    return s.cashflow.summary(account_id, days)


@router.get("/forecast")
def forecast(
    account_id: str | None = None,
    horizon_days: int = Query(30, ge=1, le=180),
    lookback_days: int = Query(90, ge=14, le=365),
    s: Services = Depends(services),
) -> dict:
    return s.cashflow.forecast(account_id, horizon_days, lookback_days)


@router.get("/recurring")
def recurring(account_id: str | None = None, s: Services = Depends(services)) -> list[dict]:
    return s.cashflow.recurring(account_id)
