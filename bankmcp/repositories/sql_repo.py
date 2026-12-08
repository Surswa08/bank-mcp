from __future__ import annotations

from datetime import datetime
from pathlib import Path

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    MetaData,
    String,
    Table,
    create_engine,
    delete,
    insert,
    select,
)
from sqlalchemy.engine import make_url

from bankmcp.models import Account, Organization, Transaction

metadata = MetaData()

organizations_t = Table(
    "organizations",
    metadata,
    Column("organization_id", String(64), primary_key=True),
    Column("legal_name", String(255)),
    Column("legal_form", String(32)),
    Column("country", String(2)),
    Column("currency", String(3)),
)
accounts_t = Table(
    "accounts",
    metadata,
    Column("account_id", String(64), primary_key=True),
    Column("name", String(255)),
    Column("iban", String(64)),
    Column("currency", String(3)),
    Column("balance", Float),
    Column("status", String(32)),
    Column("main", Boolean),
)
transactions_t = Table(
    "transactions",
    metadata,
    Column("transaction_id", String(64), primary_key=True),
    Column("account_id", String(64), index=True),
    Column("side", String(6)),
    Column("amount", Float),
    Column("currency", String(3)),
    Column("local_amount", Float, nullable=True),
    Column("local_currency", String(3), nullable=True),
    Column("operation_type", String(32)),
    Column("label", String(255)),
    Column("counterparty_name", String(255)),
    Column("counterparty_country", String(2)),
    Column("emitted_at", DateTime, index=True),
    Column("status", String(32)),
    Column("category", String(64), nullable=True),
    Column("is_fraud", Boolean, nullable=True),
)


class SqlRepository:
    """SQLAlchemy-backed repository: SQLite locally, Postgres/Aurora/RDS (or anything SQLAlchemy supports) in AWS."""

    def __init__(self, url: str):
        parsed = make_url(url)
        if parsed.drivername.startswith("sqlite") and parsed.database not in (None, "", ":memory:"):
            Path(parsed.database).parent.mkdir(parents=True, exist_ok=True)
        self.url = url
        self.engine = create_engine(url, pool_pre_ping=True)
        metadata.create_all(self.engine)

    def organization(self) -> Organization:
        with self.engine.connect() as c:
            row = c.execute(select(organizations_t).limit(1)).first()
        if row is None:
            raise LookupError("organizations table is empty - run `python scripts/seed_db.py`")
        return Organization.model_validate(dict(row._mapping))

    def accounts(self) -> list[Account]:
        with self.engine.connect() as c:
            rows = c.execute(select(accounts_t).order_by(accounts_t.c.account_id)).all()
        return [Account.model_validate(dict(r._mapping)) for r in rows]

    def transactions(
        self, account_id: str | None = None, start: datetime | None = None, end: datetime | None = None
    ) -> list[Transaction]:
        stmt = select(transactions_t).order_by(transactions_t.c.emitted_at, transactions_t.c.transaction_id)
        if account_id:
            stmt = stmt.where(transactions_t.c.account_id == account_id)
        if start:
            stmt = stmt.where(transactions_t.c.emitted_at >= start)
        if end:
            stmt = stmt.where(transactions_t.c.emitted_at < end)
        with self.engine.connect() as c:
            rows = c.execute(stmt).all()
        return [Transaction.model_validate(dict(r._mapping)) for r in rows]

    def describe(self) -> str:
        return f"db:{make_url(self.url).render_as_string(hide_password=True)}"

    # -- seeding ------------------------------------------------------------
    def is_empty(self) -> bool:
        with self.engine.connect() as c:
            return c.execute(select(transactions_t.c.transaction_id).limit(1)).first() is None

    def replace_all(self, org: Organization, accounts: list[Account], txs: list[Transaction]) -> int:
        with self.engine.begin() as c:
            for t in (transactions_t, accounts_t, organizations_t):
                c.execute(delete(t))
            c.execute(insert(organizations_t), [org.model_dump()])
            if accounts:
                c.execute(insert(accounts_t), [a.model_dump() for a in accounts])
            for i in range(0, len(txs), 1000):
                c.execute(insert(transactions_t), [t.model_dump() for t in txs[i : i + 1000]])
        return len(txs)
