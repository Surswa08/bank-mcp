"""Feature engineering + explainable rules for transaction fraud scoring.

Features are computed per account using ONLY information available at the time of each transaction
(expanding statistics, look-back windows), so scoring never peeks into the future."""
from __future__ import annotations

import numpy as np
import pandas as pd

HOUR = 3600 * 10**9
DAY = 24 * HOUR

FEATURES = [
    "amount_log", "amount_z", "count_1h", "small_count_1h", "sum_24h_log", "credit_sum_24h_log",
    "near_thr_7d", "is_new_cp", "is_night", "hour_sin", "hour_cos", "is_foreign", "is_high_risk",
    "is_round", "is_credit", "is_card", "is_transfer",
]  # fmt: skip

RULE_TEXT = {
    "AMOUNT_ANOMALY_HIGH": "Amount is far outside this account's usual range for this payment type",
    "AMOUNT_ANOMALY": "Amount is unusually high for this account and payment type",
    "VELOCITY_BURST": "5 or more debits within one hour",
    "CARD_TESTING": "3 or more small (<10) debits within one hour - typical of card testing",
    "NEW_COUNTERPARTY_LARGE": "First payment to this counterparty and amount >= 1,000",
    "HIGH_RISK_COUNTRY": "Counterparty is in a configured high-risk country",
    "FOREIGN_COUNTERPARTY": "Counterparty is outside the home country",
    "NIGHT_ACTIVITY": "Activity between 00:00 and 05:59 on a non-trivial amount",
    "ROUND_AMOUNT_TRANSFER": "Large round-amount transfer",
    "INFLOW_STRUCTURING": "2+ credits just under 10,000 within 7 days (possible structuring)",
    "RAPID_PASS_THROUGH": "Debit mirrors >= 90% of credits received in the previous 24h",
    "ANOMALY_MODEL": "Isolation Forest flags this transaction as a multivariate outlier",
    "SUPERVISED_MODEL": "Gradient-boosting model trained on labelled history rates this as likely fraud",
}


def _window_sum(ts: np.ndarray, values: np.ndarray, window: int) -> np.ndarray:
    """Sum of `values` over (t - window, t] for every row; `ts` must be sorted ascending."""
    left = np.searchsorted(ts, ts - window, side="right")
    cs = np.concatenate([[0.0], np.cumsum(values)])
    return cs[np.arange(len(ts)) + 1] - cs[left]


def build_features(df: pd.DataFrame, home_country: str, high_risk: set[str]) -> pd.DataFrame:
    f = df.sort_values(["emitted_at", "transaction_id"]).reset_index(drop=True).copy()
    is_debit = (f.side == "debit").to_numpy()
    is_credit = ~is_debit
    amt = f.amount.to_numpy(float)

    count_1h = np.zeros(len(f))
    small_1h = np.zeros(len(f))
    sum_24h = np.zeros(len(f))
    credit_24h = np.zeros(len(f))
    near_7d = np.zeros(len(f))
    near_thr = is_credit & (amt >= 9000) & (amt < 10000)
    for _, idx in f.groupby("account_id").indices.items():
        ts = f.emitted_at.to_numpy().astype("datetime64[ns]").astype("int64")[idx]
        d, c, a = is_debit[idx].astype(float), is_credit[idx].astype(float), amt[idx]
        count_1h[idx] = _window_sum(ts, d, HOUR)
        small_1h[idx] = _window_sum(ts, d * (a < 10), HOUR)
        sum_24h[idx] = _window_sum(ts, d * a, DAY)
        credit_24h[idx] = _window_sum(ts, c * a, DAY)
        near_7d[idx] = _window_sum(ts, near_thr[idx].astype(float), 7 * DAY)

    # expanding z-score of log-amount per (account, side, operation_type), prior observations only
    f["_la"] = np.log(f.amount)
    f["_la2"] = f["_la"] ** 2
    g = f.groupby(["account_id", "side", "operation_type"], sort=False)
    n = g.cumcount()
    prior_n = n.where(n > 0)
    mean = (g["_la"].cumsum() - f["_la"]) / prior_n
    var = (g["_la2"].cumsum() - f["_la2"]) / prior_n - mean**2
    std = np.sqrt(var.clip(lower=0)).clip(lower=0.25)
    z = ((f["_la"] - mean) / std).where(n >= 15, 0.0).fillna(0.0).clip(-5, 8)

    acct_n = f.groupby("account_id").cumcount()
    first_seen = ~f.duplicated(["account_id", "counterparty_name"])
    hour = f.emitted_at.dt.hour + f.emitted_at.dt.minute / 60

    f["amount_log"] = np.log1p(f.amount)
    f["amount_z"] = z
    f["count_1h"], f["small_count_1h"] = count_1h, small_1h
    f["sum_24h"], f["credit_sum_24h"] = sum_24h, credit_24h
    f["sum_24h_log"], f["credit_sum_24h_log"] = np.log1p(sum_24h), np.log1p(credit_24h)
    f["near_thr_7d"], f["is_near_thr"] = near_7d, near_thr
    f["is_new_cp"] = (first_seen & (acct_n >= 30) & (f.counterparty_name != "")).astype(int)
    f["is_night"] = (f.emitted_at.dt.hour < 6).astype(int)
    f["hour_sin"], f["hour_cos"] = np.sin(2 * np.pi * hour / 24), np.cos(2 * np.pi * hour / 24)
    f["is_foreign"] = (f.counterparty_country != home_country).astype(int)
    f["is_high_risk"] = f.counterparty_country.isin(high_risk).astype(int)
    f["is_round"] = ((f.amount % 100 == 0) & (f.amount >= 500)).astype(int)
    f["is_credit"] = is_credit.astype(int)
    f["is_card"] = (f.operation_type == "card").astype(int)
    f["is_transfer"] = (f.operation_type == "transfer").astype(int)
    return f.drop(columns=["_la", "_la2"])


def evaluate_rules(f: pd.DataFrame) -> tuple[np.ndarray, list[list[str]]]:
    """Additive, capped at 1.0. Every point of the score maps to a named, human-readable reason."""
    deb = f.side == "debit"
    cred = ~deb
    b = lambda col: f[col].astype(bool)  # noqa: E731
    rules = [
        ("AMOUNT_ANOMALY_HIGH", deb & (f.amount_z >= 3.5), 0.40),
        ("AMOUNT_ANOMALY", deb & (f.amount_z >= 2.5) & (f.amount_z < 3.5), 0.25),
        ("VELOCITY_BURST", deb & (f.count_1h >= 5), 0.30),
        ("CARD_TESTING", deb & (f.small_count_1h >= 3) & (f.amount < 10), 0.45),
        ("NEW_COUNTERPARTY_LARGE", deb & b("is_new_cp") & (f.amount >= 1000), 0.25),
        ("HIGH_RISK_COUNTRY", b("is_high_risk"), 0.40),
        ("FOREIGN_COUNTERPARTY", b("is_foreign"), 0.10),
        ("NIGHT_ACTIVITY", b("is_night") & (f.amount >= 200), 0.10),
        ("ROUND_AMOUNT_TRANSFER", deb & b("is_transfer") & b("is_round") & (f.amount >= 1000), 0.15),
        ("INFLOW_STRUCTURING", cred & b("is_near_thr") & (f.near_thr_7d >= 2), 0.45),
        ("RAPID_PASS_THROUGH", deb & (f.credit_sum_24h >= 2000) & (f.amount >= 0.9 * f.credit_sum_24h), 0.40),
    ]
    score = np.zeros(len(f))
    reasons: list[list[str]] = [[] for _ in range(len(f))]
    for code, mask, weight in rules:
        m = mask.to_numpy(bool)
        score += weight * m
        for i in np.flatnonzero(m):
            reasons[i].append(code)
    return np.clip(score, 0, 1), reasons
