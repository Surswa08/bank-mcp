"""Tiny dependency container shared by the REST API, the MCP server and the in-process UI client."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from bankmcp.config import Settings, get_settings
from bankmcp.repositories.base import Repository
from bankmcp.repositories.factory import build_repository
from bankmcp.services.cashflow import CashflowService
from bankmcp.services.fraud import FraudService
from bankmcp.services.transactions import TransactionService


@dataclass
class Services:
    repo: Repository
    transactions: TransactionService
    cashflow: CashflowService
    fraud: FraudService


def build_services(repo: Repository | None = None, settings: Settings | None = None) -> Services:
    settings = settings or get_settings()
    repo = repo or build_repository(settings)
    return Services(repo, TransactionService(repo), CashflowService(repo), FraudService(repo, settings))


@lru_cache
def get_services() -> Services:
    return build_services()
