"""Domain models. Transactions use side=credit|debit and operation_type fields."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, field_validator

_CTRL = re.compile(r"[\x00-\x1f\x7f]+")


def sanitize_text(value: str | None, max_len: int = 120) -> str:
    """Free text coming from counterparties is UNTRUSTED (it may carry prompt-injection payloads).
    Strip control characters/newlines and cap the length before it reaches an LLM or a UI."""
    if not value:
        return ""
    return " ".join(_CTRL.sub(" ", str(value)).split())[:max_len]


def naive_utc(value: datetime) -> datetime:
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


Side = Literal["credit", "debit"]


class Organization(BaseModel):
    organization_id: str
    legal_name: str
    legal_form: str = "SAS"
    country: str = "FR"
    currency: str = "EUR"
    registration_number: str = ""
    address: str = ""
    contact_email: str = ""
    phone: str = ""


class Account(BaseModel):
    account_id: str
    name: str
    iban: str = ""
    currency: str = "EUR"
    balance: float = 0.0
    status: str = "active"
    main: bool = False


class Transaction(BaseModel):
    transaction_id: str
    account_id: str
    side: Side  # credit = money in, debit = money out
    amount: float = Field(gt=0)
    currency: str = "EUR"
    local_amount: float | None = None
    local_currency: str | None = None
    operation_type: str  # card | transfer | direct_debit | income | fee | atm
    label: str = ""
    counterparty_name: str = ""
    counterparty_country: str = "FR"
    emitted_at: datetime
    status: str = "completed"
    category: str | None = None
    is_fraud: bool | None = None  # optional ground-truth label (training / evaluation only)

    @field_validator("label", "counterparty_name", mode="after")
    @classmethod
    def _clean(cls, v: str) -> str:
        return sanitize_text(v)

    @field_validator("emitted_at", mode="after")
    @classmethod
    def _utc(cls, v: datetime) -> datetime:
        return naive_utc(v)
