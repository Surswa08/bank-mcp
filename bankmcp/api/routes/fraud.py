from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from bankmcp.api.deps import services
from bankmcp.container import Services
from bankmcp.services.errors import NotFoundError

router = APIRouter(prefix="/api/v1/fraud", tags=["fraud"])


@router.get("/scan")
def scan(
    account_id: str | None = None,
    days: int = Query(30, ge=1, le=365),
    threshold: float | None = Query(None, ge=0, le=100),
    limit: int = Query(50, ge=1, le=200),
    s: Services = Depends(services),
) -> dict:
    return s.fraud.scan(account_id, days, threshold, limit)


@router.get("/model")
def model(s: Services = Depends(services)) -> dict:
    return s.fraud.model_info()


@router.get("/transactions/{transaction_id}")
def explain(transaction_id: str, s: Services = Depends(services)) -> dict:
    try:
        return s.fraud.explain(transaction_id)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
