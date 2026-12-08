from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from bankmcp.repositories.base import Repository
from bankmcp.services.frame import period_bounds, to_frame

CADENCES = [("weekly", 6, 8), ("biweekly", 13, 16), ("monthly", 27, 33)]


def _totals(d: pd.DataFrame) -> dict:
    cr, db = d[d.side == "credit"], d[d.side == "debit"]
    r = lambda x: round(float(x), 2)  # noqa: E731
    return {
        "inflow": r(cr.amount.sum()),
        "outflow": r(db.amount.sum()),
        "net": r(cr.amount.sum() - db.amount.sum()),
        "credit_count": int(len(cr)),
        "debit_count": int(len(db)),
        "avg_credit": r(cr.amount.mean()) if len(cr) else 0.0,
        "avg_debit": r(db.amount.mean()) if len(db) else 0.0,
        "largest_credit": r(cr.amount.max()) if len(cr) else 0.0,
        "largest_debit": r(db.amount.max()) if len(db) else 0.0,
    }


def _pct(cur: float, prev: float) -> float | None:
    return round((cur - prev) / prev * 100, 1) if prev else None


class CashflowService:
    """All numbers are computed here, deterministically. LLMs and UIs narrate them; they never recompute them."""

    def __init__(self, repo: Repository):
        self.repo = repo

    def _balance(self, account_id: str | None) -> float:
        return round(sum(a.balance for a in self.repo.accounts() if account_id in (None, a.account_id)), 2)

    def summary(self, account_id: str | None = None, days: int = 30, as_of: datetime | None = None) -> dict:
        df = to_frame(self.repo.transactions(account_id))
        balance = self._balance(account_id)
        if df.empty:
            return {"account_id": account_id, "days": days, "balance": balance, "current": _totals(df), "empty": True}
        start, end = period_bounds(df, days, as_of)
        cur = df[(df.emitted_at >= start) & (df.emitted_at < end)]
        prev = df[(df.emitted_at >= start - pd.Timedelta(days=days)) & (df.emitted_at < start)]
        t_cur, t_prev = _totals(cur), _totals(prev)

        debits = cur[cur.side == "debit"]
        by_cat = (
            debits.assign(category=debits.category.fillna("uncategorized"))
            .groupby("category")
            .amount.sum()
            .sort_values(ascending=False)
        )
        by_cat_in = (
            cur[cur.side == "credit"]
            .assign(category=lambda x: x.category.fillna("uncategorized"))
            .groupby("category")
            .amount.sum()
            .sort_values(ascending=False)
        )
        by_op = cur.groupby(["operation_type", "side"]).amount.agg(["sum", "count"]).reset_index()

        idx = pd.date_range(start.normalize(), end.normalize() - pd.Timedelta(days=1), freq="D")
        daily = (
            cur.assign(date=cur.emitted_at.dt.normalize())
            .pivot_table(index="date", columns="side", values="amount", aggfunc="sum", fill_value=0.0)
            .reindex(idx, fill_value=0.0)
            .reindex(columns=["credit", "debit"], fill_value=0.0)
        )
        daily["net"] = daily["credit"] - daily["debit"]
        daily["cumulative_net"] = daily["net"].cumsum()

        burn = t_cur["outflow"] / days
        net_burn = -t_cur["net"] / days
        return {
            "account_id": account_id,
            "period": {"start": start.date().isoformat(), "end": (end - pd.Timedelta(days=1)).date().isoformat(), "days": days},
            "balance": balance,
            "current": t_cur,
            "previous": t_prev,
            "change_pct": {
                "inflow": _pct(t_cur["inflow"], t_prev["inflow"]),
                "outflow": _pct(t_cur["outflow"], t_prev["outflow"]),
                "net": _pct(t_cur["net"], t_prev["net"]) if t_prev["net"] > 0 else None,
            },
            "daily_burn_rate": round(burn, 2),
            "runway_days": round(balance / net_burn, 1) if net_burn > 0 and balance > 0 else None,
            "outflow_by_category": [
                {"category": k, "amount": round(float(v), 2), "share_pct": round(v / t_cur["outflow"] * 100, 1)}
                for k, v in by_cat.head(10).items()
            ],
            "inflow_by_category": [{"category": k, "amount": round(float(v), 2)} for k, v in by_cat_in.head(10).items()],
            "by_operation_type": [
                {"operation_type": r.operation_type, "side": r.side, "amount": round(float(r["sum"]), 2), "count": int(r["count"])}
                for _, r in by_op.iterrows()
            ],
            "daily": [
                {"date": d.date().isoformat(), "inflow": round(float(r.credit), 2), "outflow": round(float(r.debit), 2),
                 "net": round(float(r.net), 2), "cumulative_net": round(float(r.cumulative_net), 2)}
                for d, r in daily.iterrows()
            ],
        }  # fmt: skip

    def recurring(self, account_id: str | None = None, min_occurrences: int = 3) -> list[dict]:
        df = to_frame(self.repo.transactions(account_id))
        items: list[dict] = []
        if df.empty:
            return items
        for (side, cp), g in df.groupby(["side", "counterparty_name"]):
            if len(g) < min_occurrences or not cp:
                continue
            gaps = g.emitted_at.diff().dt.total_seconds().dropna() / 86400
            med = float(gaps.median())
            cadence = next((n for n, lo, hi in CADENCES if lo <= med <= hi), None)
            mean = g.amount.mean()
            if cadence is None or mean == 0 or g.amount.std(ddof=0) / mean > 0.2:
                continue
            last = g.emitted_at.max()
            cat = g.category.dropna().mode()
            items.append(
                {
                    "side": side,
                    "counterparty_name": cp,
                    "category": cat.iloc[0] if len(cat) else None,
                    "cadence": cadence,
                    "median_amount": round(float(g.amount.median()), 2),
                    "occurrences": int(len(g)),
                    "last_date": last.date().isoformat(),
                    "next_expected": (last + timedelta(days=round(med))).date().isoformat(),
                    "interval_days": round(med),
                    "annualized": round(float(g.amount.median()) * 365 / med, 2),
                }
            )
        return sorted(items, key=lambda i: (i["side"], -i["annualized"]))

    def forecast(self, account_id: str | None = None, horizon_days: int = 30, lookback_days: int = 90) -> dict:
        """Run-rate forecast: (non-recurring daily mean) + (recurring items on their next due dates).
        Band = +/-1.28 sigma of daily net (80% interval), widening with sqrt(t)."""
        df = to_frame(self.repo.transactions(account_id))
        balance = self._balance(account_id)
        if df.empty:
            return {"starting_balance": balance, "horizon_days": horizon_days, "projection": []}
        recurring = self.recurring(account_id)
        keys = {(r["side"], r["counterparty_name"]) for r in recurring}
        start, end = period_bounds(df, lookback_days)
        win = df[(df.emitted_at >= start) & (df.emitted_at < end)]
        is_rec = [(s, c) in keys for s, c in zip(win.side, win.counterparty_name, strict=True)]
        base = win[~np.array(is_rec, dtype=bool)]
        signed = pd.Series(np.where(base.side == "credit", base.amount, -base.amount), index=base.emitted_at)
        daily = signed.groupby(signed.index.normalize()).sum().reindex(
            pd.date_range(start.normalize(), end.normalize() - pd.Timedelta(days=1)), fill_value=0.0
        )
        mu, sigma = float(daily.mean()), float(daily.std(ddof=0))

        first_day = end.normalize()
        scheduled: dict[pd.Timestamp, float] = {}
        for r in recurring:
            nxt = pd.Timestamp(r["next_expected"])
            while nxt < first_day:
                nxt += pd.Timedelta(days=r["interval_days"])
            while nxt < first_day + pd.Timedelta(days=horizon_days):
                scheduled[nxt] = scheduled.get(nxt, 0.0) + (r["median_amount"] if r["side"] == "credit" else -r["median_amount"])
                nxt += pd.Timedelta(days=r["interval_days"])

        proj, bal = [], balance
        for k in range(1, horizon_days + 1):
            day = first_day + pd.Timedelta(days=k - 1)
            net = mu + scheduled.get(day, 0.0)
            bal += net
            band = 1.28 * sigma * np.sqrt(k)
            proj.append({"date": day.date().isoformat(), "expected_net": round(net, 2), "balance_expected": round(bal, 2),
                         "balance_low": round(bal - band, 2), "balance_high": round(bal + band, 2)})  # fmt: skip
        neg = next((p["date"] for p in proj if p["balance_expected"] < 0), None)
        risk = next((p["date"] for p in proj if p["balance_low"] < 0), None)
        return {
            "account_id": account_id,
            "starting_balance": balance,
            "horizon_days": horizon_days,
            "lookback_days": lookback_days,
            "baseline_daily_net": round(mu, 2),
            "min_expected_balance": min(p["balance_expected"] for p in proj),
            "first_negative_date": neg,
            "first_date_balance_at_risk": risk,
            "recurring_items_used": len(recurring),
            "projection": proj,
        }
