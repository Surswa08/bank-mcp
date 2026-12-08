from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from bankmcp.client import BankClient, make_client
from bankmcp.config import get_settings
from bankmcp.container import build_services
from bankmcp.repositories.factory import build_repository
from bankmcp.repositories.json_repo import JsonRepository
from bankmcp.repositories.sql_repo import SqlRepository

SETTINGS = get_settings()
LEVEL_ICON = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "🟢"}


# --------------------------------------------------------------------------- clients & cache
@st.cache_resource(show_spinner=False)
def _local_client(kind: str, location: str) -> BankClient:
    repo = build_repository(SETTINGS, data_source=kind, json_path=location, database_url=location)
    return make_client(SETTINGS, mode="local", services=build_services(repo, SETTINGS))


@st.cache_resource(show_spinner=False)
def _remote_client(base_url: str, api_key: str) -> BankClient:
    return make_client(SETTINGS, mode="api", base_url=base_url, api_key=api_key or None)


@st.cache_data(ttl=30, show_spinner=False)
def call(_client: BankClient, key: str, method: str, **params):
    """Cache any client call; `key` identifies the backend so different sources never share entries."""
    return getattr(_client, method)(**params)


def money(x: float | None) -> str:
    return "-" if x is None else f"€{x:,.0f}"


# --------------------------------------------------------------------------- sidebar
def sidebar() -> tuple[BankClient, str]:
    st.sidebar.title("🏦 Bank MCP")
    default_remote = SETTINGS.backend_mode == "api"
    backend = st.sidebar.radio("Backend", ["Local (in-process)", "Remote API (AWS)"], index=int(default_remote))
    if backend.startswith("Remote"):
        url = st.sidebar.text_input("API base URL (CloudFront)", SETTINGS.api_base_url)
        key = st.sidebar.text_input("API key", SETTINGS.api_key or "", type="password")
        return _remote_client(url, key), f"api:{url}"

    sources = ["Sample JSON", "Upload JSON", "Database"]
    source = st.sidebar.radio("Data source", sources, index=2 if SETTINGS.data_source == "db" else 0)
    if source == "Sample JSON":
        catalog_path = Path(SETTINGS.json_path) / "organizations.json"
        catalog = json.loads(catalog_path.read_text(encoding="utf-8")) if catalog_path.exists() else []
        if catalog:
            options = {f"{org['legal_name']} · {org['organization_id']}": org for org in catalog}
            selected_label = st.sidebar.selectbox("Synthetic organization", list(options))
            selected = options[selected_label]
            if selected["organization_id"] != "org_001":
                folder = Path(tempfile.gettempdir()) / f"bankmcp_{selected['organization_id']}"
                folder.mkdir(exist_ok=True)
                source_folder = Path(SETTINGS.json_path)
                for name in ("accounts.json", "transactions.json"):
                    (folder / name).write_bytes((source_folder / name).read_bytes())
                (folder / "organization.json").write_text(json.dumps(selected, indent=2), encoding="utf-8")
                location = str(folder)
            else:
                location = SETTINGS.json_path
            key = f"json:{location}"
            return _local_client("json", location), key
        return _local_client("json", SETTINGS.json_path), f"json:{SETTINGS.json_path}"

    if source == "Upload JSON":
        st.sidebar.caption("transactions.json is required; accounts/organization are derived if omitted.")
        up_t = st.sidebar.file_uploader("transactions.json", type="json")
        up_a = st.sidebar.file_uploader("accounts.json (optional)", type="json")
        up_o = st.sidebar.file_uploader("organization.json (optional)", type="json")
        if up_t is None:
            st.info("Upload a transactions.json in the sidebar, or switch to *Sample JSON*.")
            st.stop()
        blobs = {"transactions": up_t.getvalue(), "accounts": up_a.getvalue() if up_a else b"", "organization": up_o.getvalue() if up_o else b""}
        digest = hashlib.sha256(b"|".join(blobs.values())).hexdigest()[:12]
        folder = Path(tempfile.gettempdir()) / f"bankmcp_{digest}"
        folder.mkdir(exist_ok=True)
        for name, data in blobs.items():
            if data:
                (folder / f"{name}.json").write_bytes(data)
        return _local_client("json", str(folder)), f"upload:{digest}"

    url = st.sidebar.text_input("SQLAlchemy URL", SETTINGS.database_url, help="sqlite:///data/bank.db or postgresql+psycopg://user:pass@host/db")
    if st.sidebar.button("Seed DB from sample JSON", help="Replaces the content of the target database"):
        src = JsonRepository(SETTINGS.json_path)
        n = SqlRepository(url).replace_all(src.organization(), src.accounts(), src.transactions())
        st.cache_data.clear()
        st.sidebar.success(f"Seeded {n} transactions")
    try:
        client = _local_client("db", url)
        if client.s.repo.is_empty():  # type: ignore[attr-defined]
            st.warning("Database is empty - click **Seed DB from sample JSON** in the sidebar.")
            st.stop()
    except Exception as exc:  # noqa: BLE001
        st.error(f"Cannot open database: {exc}")
        st.stop()
    return client, f"db:{url}"


# --------------------------------------------------------------------------- tabs
def tab_overview(client, key, account_id, days):
    s = call(client, key, "cashflow_summary", account_id=account_id, days=days)
    if s.get("empty"):
        st.info("No transactions for this selection.")
        return
    c, ch = s["current"], s["change_pct"]
    delta = lambda v: None if v is None else f"{v:+.1f}% vs previous {days}d"  # noqa: E731
    cols = st.columns(5)
    cols[0].metric("Balance", money(s["balance"]))
    cols[1].metric("Cash inflow (credits)", money(c["inflow"]), delta(ch["inflow"]))
    cols[2].metric("Cash outflow (debits)", money(c["outflow"]), delta(ch["outflow"]), delta_color="inverse")
    cols[3].metric("Net cash flow", money(c["net"]))
    cols[4].metric("Runway", f"{s['runway_days']:.0f} days" if s["runway_days"] else "Net positive")
    st.caption(f"Window {s['period']['start']} → {s['period']['end']} · {c['credit_count']} credits · {c['debit_count']} debits")

    d = pd.DataFrame(s["daily"])
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_bar(x=d.date, y=d.inflow, name="Inflow", marker_color="#2da44e")
    fig.add_bar(x=d.date, y=-d.outflow, name="Outflow", marker_color="#cf222e")
    fig.add_scatter(x=d.date, y=d.cumulative_net, name="Cumulative net", mode="lines", line=dict(color="#0969da", width=3), secondary_y=True)
    fig.update_layout(barmode="relative", height=380, margin=dict(t=30, b=0), legend=dict(orientation="h", y=1.1))
    st.plotly_chart(fig, width="stretch")

    left, right = st.columns(2)
    cat = pd.DataFrame(s["outflow_by_category"])
    if not cat.empty:
        left.subheader("Outflow by category")
        left.plotly_chart(px.bar(cat, x="amount", y="category", orientation="h", text="share_pct").update_layout(height=320, yaxis=dict(autorange="reversed"), margin=dict(t=10)), width="stretch")
    op = pd.DataFrame(s["by_operation_type"])
    if not op.empty:
        right.subheader("Credits vs debits by operation")
        right.plotly_chart(px.bar(op, x="operation_type", y="amount", color="side", barmode="group", color_discrete_map={"credit": "#2da44e", "debit": "#cf222e"}).update_layout(height=320, margin=dict(t=10)), width="stretch")


def tab_transactions(client, key, account_id):
    c1, c2, c3, c4 = st.columns(4)
    side = c1.selectbox("Side", ["all", "credit", "debit"])
    min_amount = c2.number_input("Min amount", min_value=0.0, value=0.0, step=100.0)
    per_page = c3.selectbox("Rows per page", [25, 50, 100])
    page = c4.number_input("Page", min_value=1, value=1, step=1)
    res = call(client, key, "transactions", account_id=account_id, side=None if side == "all" else side,
               min_amount=min_amount or None, page=int(page), per_page=per_page)  # fmt: skip
    m = res["meta"]
    st.caption(f"{m['total_count']} transactions · page {m['current_page']}/{m['total_pages']}")
    df = pd.DataFrame(res["transactions"])
    if df.empty:
        st.info("No transactions match.")
        return
    st.dataframe(df[["emitted_at", "transaction_id", "account_id", "side", "amount", "currency", "operation_type", "category", "counterparty_name", "counterparty_country", "label"]],
                 width="stretch", hide_index=True)  # fmt: skip
    st.caption("`label` and `counterparty_name` are untrusted third-party text; control characters are stripped on load.")


def tab_fraud(client, key, account_id, days):
    info = call(client, key, "fraud_model")
    thr = st.slider("Alert threshold (risk score)", 20, 95, int(info["alert_threshold"]))
    scan = call(client, key, "fraud_scan", account_id=account_id, days=days, threshold=float(thr), limit=200)
    k = st.columns(4)
    k[0].metric("Scanned", scan["scanned"])
    k[1].metric("Flagged", scan["flagged"])
    k[2].metric("Flagged amount", money(scan["flagged_amount"]))
    k[3].metric("Critical", scan["by_level"].get("critical", 0))
    alerts = scan["alerts"]
    if not alerts:
        st.success("No transaction above the threshold in this window.")
    else:
        df = pd.DataFrame(alerts)
        df["level"] = df.risk_level.map(lambda v: f"{LEVEL_ICON[v]} {v}")
        df["reasons"] = df.reasons.map(lambda rs: ", ".join(r["code"] for r in rs))
        st.dataframe(df[["emitted_at", "transaction_id", "side", "amount", "operation_type", "counterparty_name", "counterparty_country", "risk_score", "level", "reasons"]],
                     width="stretch", hide_index=True,
                     column_config={"risk_score": st.column_config.ProgressColumn("Risk", min_value=0, max_value=100, format="%.0f")})  # fmt: skip
        pick = st.selectbox("Inspect a transaction", df.transaction_id)
        e = call(client, key, "fraud_explain", transaction_id=pick)
        a, b = st.columns([1, 2])
        a.metric("Risk score", f"{e['risk_score']:.0f} / 100", e["risk_level"])
        a.write({k: v for k, v in e["components"].items()})
        b.markdown("**Why it was flagged**")
        for r in e["reasons"]:
            b.markdown(f"- `{r['code']}` - {r['description']}")
        b.markdown("**Behavioural signals**")
        b.dataframe(pd.Series(e["signals"], name="value").astype(str).to_frame(), width="stretch")

    top = call(client, key, "fraud_scan", account_id=account_id, days=days, threshold=0, limit=10)
    with st.expander("Anomaly findings - top 10 risk scores", expanded=bool(top["alerts"])):
        if not top["alerts"]:
            st.info("No transactions are available for anomaly scoring.")
        else:
            top_df = pd.DataFrame(top["alerts"])
            top_df["level"] = top_df.risk_level.map(lambda v: f"{LEVEL_ICON[v]} {v}")
            top_df["reasons"] = top_df.reasons.map(lambda rs: ", ".join(r["code"] for r in rs))
            st.dataframe(
                top_df[["emitted_at", "transaction_id", "amount", "counterparty_name", "risk_score", "level", "reasons"]],
                width="stretch",
                hide_index=True,
                column_config={
                    "risk_score": st.column_config.ProgressColumn("Risk", min_value=0, max_value=100, format="%.0f")
                },
            )

    with st.expander("Model details & evaluation"):
        st.write(f"**{info['type']}** · {info['scored_transactions']} transactions scored")
        if info.get("evaluation"):
            ev = info["evaluation"]
            m = st.columns(4)
            m[0].metric("ROC AUC", ev["roc_auc"])
            m[1].metric("Precision @ thr", ev["precision_at_threshold"])
            m[2].metric("Recall @ thr", ev["recall_at_threshold"])
            m[3].metric("Fraud labels", ev["fraud_labels"])
            st.caption(ev["note"])
        else:
            st.caption("No labelled history found (`is_fraud` column): running rules + Isolation Forest only.")


def tab_forecast(client, key, account_id):
    horizon = st.slider("Forecast horizon (days)", 14, 120, 30)
    f = call(client, key, "cashflow_forecast", account_id=account_id, horizon_days=horizon)
    p = pd.DataFrame(f["projection"])
    if p.empty:
        st.info("Not enough data.")
        return
    k = st.columns(3)
    k[0].metric("Starting balance", money(f["starting_balance"]))
    k[1].metric("Lowest expected balance", money(f["min_expected_balance"]))
    k[2].metric("First date balance at risk (80% band)", f["first_date_balance_at_risk"] or "none")
    fig = go.Figure()
    fig.add_scatter(x=p.date, y=p.balance_high, line=dict(width=0), showlegend=False, hoverinfo="skip")
    fig.add_scatter(x=p.date, y=p.balance_low, fill="tonexty", fillcolor="rgba(9,105,218,0.15)", line=dict(width=0), name="80% band")
    fig.add_scatter(x=p.date, y=p.balance_expected, name="Expected balance", line=dict(color="#0969da", width=3))
    fig.update_layout(height=380, margin=dict(t=20), legend=dict(orientation="h", y=1.1))
    st.plotly_chart(fig, width="stretch")
    st.subheader("Recurring payments")
    rec = pd.DataFrame(call(client, key, "recurring", account_id=account_id))
    if rec.empty:
        st.caption("None detected.")
    else:
        st.dataframe(rec[["side", "counterparty_name", "category", "cadence", "median_amount", "occurrences", "last_date", "next_expected", "annualized"]], width="stretch", hide_index=True)


def tab_connect(key: str):
    base = key.removeprefix("api:") if key.startswith("api:") else "https://<your-cloudfront-domain>"
    st.markdown("### Run the same tools as an MCP server")
    st.markdown("**Local (stdio)** - Claude Desktop `claude_desktop_config.json`:")
    st.code('{\n  "mcpServers": {\n    "bank": {\n      "command": "python",\n      "args": ["-m", "bankmcp.mcp_server"],\n      "cwd": "/path/to/bank-mcp"\n    }\n  }\n}', language="json")
    st.markdown("**Remote (AWS, streamable HTTP)** - Claude Code:")
    st.code(f'claude mcp add --transport http bank {base}/mcp --header "X-API-Key: $BANK_API_KEY"', language="bash")
    st.markdown("**Point this Streamlit app at AWS** - no code change:")
    st.code(f"BANK_BACKEND_MODE=api\nBANK_API_BASE_URL={base}\nBANK_API_KEY=...", language="bash")


# --------------------------------------------------------------------------- main
def main() -> None:
    st.set_page_config(page_title="Bank MCP - cash flow & fraud", page_icon="🏦", layout="wide")
    client, key = sidebar()
    try:
        org, accounts = call(client, key, "organization"), call(client, key, "accounts")
    except Exception as exc:  # noqa: BLE001
        st.error(f"Backend not reachable: {exc}")
        st.stop()
    options = {"All accounts": None, **{f"{a['name']} · {a['account_id']}": a["account_id"] for a in accounts}}
    account_id = options[st.sidebar.selectbox("Account", list(options))]
    days = st.sidebar.slider("Window (days)", 7, 180, 30)
    st.sidebar.caption(f"Backend: {client.name}")

    st.title(f"{org['legal_name']}")
    st.caption(f"{org['legal_form']} · {org['country']} · read-only analytics, nothing here can move money")
    tabs = st.tabs(["Overview", "Transactions", "Fraud", "Forecast", "Connect (MCP / AWS)"])
    try:
        with tabs[0]:
            tab_overview(client, key, account_id, days)
        with tabs[1]:
            tab_transactions(client, key, account_id)
        with tabs[2]:
            tab_fraud(client, key, account_id, days)
        with tabs[3]:
            tab_forecast(client, key, account_id)
        with tabs[4]:
            tab_connect(key)
    except Exception as exc:  # noqa: BLE001
        st.error(f"Request failed: {exc}")
