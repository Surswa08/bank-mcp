from __future__ import annotations

from datetime import datetime

import pandas as pd

from bankmcp.models import Transaction, naive_utc

COLUMNS = [
    "transaction_id", "account_id", "side", "amount", "currency", "local_amount", "local_currency",
    "operation_type", "label", "counterparty_name", "counterparty_country", "emitted_at", "status",
    "category", "is_fraud",
]  # fmt: skip


def to_frame(txs: list[Transaction]) -> pd.DataFrame:
    if not txs:
        return pd.DataFrame(columns=COLUMNS).astype({"amount": float, "emitted_at": "datetime64[ns]"})
    df = pd.DataFrame([t.model_dump() for t in txs], columns=COLUMNS)
    df["emitted_at"] = pd.to_datetime(df["emitted_at"]).astype("datetime64[ns]")
    df["amount"] = df["amount"].astype(float)
    df = df[df["status"] != "declined"]
    return df.sort_values(["emitted_at", "transaction_id"]).reset_index(drop=True)


def period_bounds(df: pd.DataFrame, days: int, as_of: datetime | None = None) -> tuple[pd.Timestamp, pd.Timestamp]:
    """[start, end) covering `days` full days. Defaults to ending after the last day with data,
    so static sample files always look 'current'."""
    if as_of is not None:
        end = pd.Timestamp(naive_utc(as_of))
    else:
        end = df["emitted_at"].max().normalize() + pd.Timedelta(days=1)
    return end - pd.Timedelta(days=days), end
