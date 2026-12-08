import pytest

from bankmcp.services.errors import NotFoundError


def test_pagination_meta(services):
    p1 = services.transactions.list(per_page=10, page=1)
    assert len(p1["transactions"]) == 10 and p1["meta"]["next_page"] == 2 and p1["meta"]["prev_page"] is None
    last = services.transactions.list(per_page=10, page=p1["meta"]["total_pages"])
    assert last["meta"]["next_page"] is None
    assert all("is_fraud" not in t for t in p1["transactions"])  # ground truth never leaks


def test_filters_and_sort(services):
    credits = services.transactions.list(side="credit", per_page=100, sort_by="amount:desc")["transactions"]
    assert credits and all(t["side"] == "credit" for t in credits)
    assert [t["amount"] for t in credits] == sorted((t["amount"] for t in credits), reverse=True)
    with pytest.raises(ValueError):
        services.transactions.list(sort_by="label:asc")


def test_cashflow_identities(services):
    s = services.cashflow.summary(days=30)
    c = s["current"]
    assert c["net"] == pytest.approx(c["inflow"] - c["outflow"], abs=0.01)
    assert sum(d["inflow"] for d in s["daily"]) == pytest.approx(c["inflow"], abs=0.05)
    assert sum(d["outflow"] for d in s["daily"]) == pytest.approx(c["outflow"], abs=0.05)
    assert len(s["daily"]) == 30


def test_recurring_finds_rent_and_payroll(services):
    names = {r["counterparty_name"] for r in services.cashflow.recurring()}
    assert {"SCI Haussmann Immo", "Salary - L. Martin"} <= names


def test_forecast_shape(services):
    f = services.cashflow.forecast(horizon_days=21)
    assert len(f["projection"]) == 21
    assert all(p["balance_low"] <= p["balance_expected"] <= p["balance_high"] for p in f["projection"])


def test_fraud_detects_planted_patterns(services):
    info = services.fraud.model_info()
    ev = info["evaluation"]
    assert ev["roc_auc"] > 0.95 and ev["precision_at_threshold"] >= 0.9 and ev["recall_at_threshold"] >= 0.6
    scan = services.fraud.scan(days=200, limit=200)
    codes = {r["code"] for a in scan["alerts"] for r in a["reasons"]}
    assert {"CARD_TESTING", "HIGH_RISK_COUNTRY", "INFLOW_STRUCTURING", "RAPID_PASS_THROUGH"} <= codes


def test_fraud_is_deterministic(services):
    a = services.fraud.scan(days=200)["alerts"]
    services.fraud._cache = None
    b = services.fraud.scan(days=200)["alerts"]
    assert [x["transaction_id"] for x in a] == [x["transaction_id"] for x in b]


def test_explain_and_not_found(services):
    top = services.fraud.scan(days=200, limit=1)["alerts"][0]
    e = services.fraud.explain(top["transaction_id"])
    assert e["reasons"] and "signals" in e and "components" in e
    with pytest.raises(NotFoundError):
        services.fraud.explain("txn_nope")
