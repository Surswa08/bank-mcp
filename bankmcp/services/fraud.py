from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier, IsolationForest
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.model_selection import StratifiedKFold, cross_val_predict

from bankmcp.config import Settings
from bankmcp.repositories.base import Repository
from bankmcp.services.errors import NotFoundError
from bankmcp.services.frame import period_bounds, to_frame
from bankmcp.services.fraud_features import FEATURES, RULE_TEXT, build_features, evaluate_rules

SEED = 42
LEVELS = [(80, "critical"), (60, "high"), (40, "medium"), (0, "low")]


def risk_level(score: float) -> str:
    return next(name for floor, name in LEVELS if score >= floor)


@dataclass
class _Scored:
    stamp: tuple
    df: pd.DataFrame
    info: dict


class FraudService:
    """Hybrid, deterministic (fixed seeds) fraud scorer:

    rules (explainable)  +  Isolation Forest (unsupervised outliers)  +  optional gradient boosting
    (only when labelled history exists; out-of-fold predictions keep historical scores honest)."""

    def __init__(self, repo: Repository, settings: Settings):
        self.repo = repo
        self.settings = settings
        self._cache: _Scored | None = None

    # ------------------------------------------------------------------ model
    def _scored(self) -> _Scored:
        txs = self.repo.transactions()
        stamp = (len(txs), round(sum(t.amount for t in txs), 2), txs[-1].transaction_id if txs else "")
        if self._cache and self._cache.stamp == stamp:
            return self._cache
        if not txs:
            raise NotFoundError("no transactions available to score")

        org = self.repo.organization()
        f = build_features(
            to_frame(txs), self.settings.home_country or org.country, self.settings.high_risk_set
        )
        rules, reason_codes = evaluate_rules(f)
        X = f[FEATURES].to_numpy(float)

        iso = IsolationForest(n_estimators=200, contamination=0.02, random_state=SEED).fit(X)
        anomaly = np.clip(-iso.decision_function(X) / 0.12, 0, 1)

        labels = f["is_fraud"].map({True: 1.0, False: 0.0})
        lm = labels.notna().to_numpy()
        y = labels[lm].astype(int).to_numpy()
        supervised = None
        if lm.sum() >= 200 and 10 <= y.sum() <= len(y) - 10:
            gb = GradientBoostingClassifier(n_estimators=150, max_depth=3, random_state=SEED)
            supervised = np.zeros(len(f))
            supervised[lm] = cross_val_predict(
                gb, X[lm], y, cv=StratifiedKFold(5, shuffle=True, random_state=SEED), method="predict_proba"
            )[:, 1]
            if (~lm).any():
                supervised[~lm] = gb.fit(X[lm], y).predict_proba(X[~lm])[:, 1]

        if supervised is None:
            risk = rules + 0.25 * anomaly
        else:
            risk = 0.5 * supervised + 0.4 * rules + 0.1 * anomaly
        f["rules_score"], f["anomaly_score"] = rules, anomaly
        f["supervised_score"] = supervised if supervised is not None else np.nan
        f["risk_score"] = np.clip(risk, 0, 1) * 100
        f["reasons"] = [
            codes
            + (["ANOMALY_MODEL"] if anomaly[i] >= 0.5 else [])
            + (["SUPERVISED_MODEL"] if supervised is not None and supervised[i] >= 0.5 else [])
            for i, codes in enumerate(reason_codes)
        ]

        info = {
            "type": "rules + isolation_forest" + (" + gradient_boosting" if supervised is not None else ""),
            "supervised": supervised is not None,
            "scored_transactions": int(len(f)),
            "features": FEATURES,
            "alert_threshold": self.settings.fraud_alert_threshold,
            "evaluation": self._evaluate(f, lm, y) if supervised is not None else None,
        }
        self._cache = _Scored(stamp, f, info)
        return self._cache

    def _evaluate(self, f: pd.DataFrame, lm: np.ndarray, y: np.ndarray) -> dict:
        s = f.loc[lm, "risk_score"].to_numpy()
        pred = s >= self.settings.fraud_alert_threshold
        tp = int((pred & (y == 1)).sum())
        return {
            "labelled_transactions": int(lm.sum()),
            "fraud_labels": int(y.sum()),
            "roc_auc": round(float(roc_auc_score(y, s)), 4),
            "average_precision": round(float(average_precision_score(y, s)), 4),
            "precision_at_threshold": round(tp / pred.sum(), 4) if pred.sum() else None,
            "recall_at_threshold": round(tp / y.sum(), 4),
            "alerts_at_threshold": int(pred.sum()),
            "note": "Out-of-fold scores on labelled history (random 5-fold CV). On synthetic data these are optimistic.",
        }

    # ------------------------------------------------------------------ views
    @staticmethod
    def _alert(r: pd.Series) -> dict:
        return {
            "transaction_id": r.transaction_id,
            "account_id": r.account_id,
            "emitted_at": r.emitted_at.isoformat(),
            "side": r.side,
            "amount": round(float(r.amount), 2),
            "currency": r.currency,
            "operation_type": r.operation_type,
            "label": r.label,
            "counterparty_name": r.counterparty_name,
            "counterparty_country": r.counterparty_country,
            "risk_score": round(float(r.risk_score), 1),
            "risk_level": risk_level(float(r.risk_score)),
            "reasons": [{"code": c, "description": RULE_TEXT[c]} for c in r.reasons],
        }

    def scan(
        self,
        account_id: str | None = None,
        days: int = 30,
        threshold: float | None = None,
        limit: int = 50,
        as_of: datetime | None = None,
    ) -> dict:
        s = self._scored()
        thr = self.settings.fraud_alert_threshold if threshold is None else threshold
        d = s.df if account_id is None else s.df[s.df.account_id == account_id]
        start, end = period_bounds(s.df, days, as_of)
        win = d[(d.emitted_at >= start) & (d.emitted_at < end)]
        flagged = win[win.risk_score >= thr].sort_values("risk_score", ascending=False)
        return {
            "account_id": account_id,
            "period": {"start": start.date().isoformat(), "end": (end - pd.Timedelta(days=1)).date().isoformat(), "days": days},
            "threshold": thr,
            "scanned": int(len(win)),
            "flagged": int(len(flagged)),
            "flagged_amount": round(float(flagged.amount.sum()), 2),
            "by_level": {lvl: int(sum(1 for v in flagged.risk_score if risk_level(v) == lvl)) for _, lvl in LEVELS[:3]},
            "alerts": [self._alert(r) for _, r in flagged.head(limit).iterrows()],
            "model": s.info["type"],
        }  # fmt: skip

    def explain(self, transaction_id: str) -> dict:
        s = self._scored()
        hit = s.df[s.df.transaction_id == transaction_id]
        if hit.empty:
            raise NotFoundError(f"transaction {transaction_id} not found")
        r = hit.iloc[0]
        out = self._alert(r)
        out["components"] = {
            "rules_score": round(float(r.rules_score), 3),
            "anomaly_score": round(float(r.anomaly_score), 3),
            "supervised_score": None if pd.isna(r.supervised_score) else round(float(r.supervised_score), 3),
        }
        out["signals"] = {
            "amount_zscore_log": round(float(r.amount_z), 2),
            "debits_last_hour": int(r.count_1h),
            "small_debits_last_hour": int(r.small_count_1h),
            "debit_total_last_24h": round(float(r.sum_24h), 2),
            "credit_total_last_24h": round(float(r.credit_sum_24h), 2),
            "first_payment_to_counterparty": bool(r.is_new_cp),
            "night_time": bool(r.is_night),
            "foreign_counterparty": bool(r.is_foreign),
            "round_amount": bool(r.is_round),
        }
        return out

    def model_info(self) -> dict:
        return self._scored().info
