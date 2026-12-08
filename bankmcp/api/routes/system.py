from __future__ import annotations

from fastapi import APIRouter, Depends

from bankmcp import __version__
from bankmcp.api.deps import services
from bankmcp.container import Services

router = APIRouter()


@router.get("/health", tags=["system"])
def health(s: Services = Depends(services)) -> dict:
    return {"status": "ok", "version": __version__, "data_source": s.repo.describe()}


@router.get("/api/v1/organization", tags=["accounts"])
def organization(s: Services = Depends(services)) -> dict:
    return s.repo.organization().model_dump()


@router.get("/api/v1/accounts", tags=["accounts"])
def accounts(s: Services = Depends(services)) -> list[dict]:
    return [a.model_dump() for a in s.repo.accounts()]
