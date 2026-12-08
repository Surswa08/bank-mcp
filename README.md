# bank-mcp

Banking **credit / debit / cash-inflow analytics and fraud prediction**, exposed three ways from one service layer:

| Surface | Run | For |
|---|---|---|
| **Streamlit app** | `streamlit run streamlit_app.py` | humans, runs locally with no server |
| **FastAPI REST** | `uvicorn bankmcp.api.main:app` | apps, the UI in "remote" mode |
| **MCP server** | `python -m bankmcp.mcp_server` (stdio) or `POST /mcp` (HTTP) | Claude Desktop / Claude Code / agents |

Data comes from **JSON** (local dir or `s3://`) or a **database** (SQLite, Postgres/RDS, anything SQLAlchemy). Switching is one env var.
Everything is **read-only**: no tool can move money.

```
                 ┌────────────── Streamlit ──────────────┐
                 │  LocalClient ──┐      ┌── HttpClient  │   BANK_BACKEND_MODE=local|api
                 └────────────────┼──────┼───────────────┘
                                  ▼      ▼
 Claude / agents ── MCP /mcp ─▶  FastAPI (routes)  ◀── CloudFront ◀── users
                                  │
                          services (deterministic)
                  transactions · cashflow · fraud (rules + IsolationForest + GBM)
                                  │
                          repositories (Protocol)
                        JsonRepository │ SqlRepository
                     local dir / S3    │  SQLite / RDS Postgres
```

## 1. Run locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
make data          # optional: regenerate the deterministic sample (907 txns, 55 injected frauds)
streamlit run streamlit_app.py
```

The generator also creates `data/sample/organizations.json` with 11 synthetic organization profiles. It remains backward-compatible:
`organization.json` is the default profile, and `organizations.json` is the catalog.

Sidebar: *Sample JSON*, *Upload JSON* (only `transactions.json` is required), or *Database*
(`sqlite:///data/bank.db` by default; **Seed DB from sample JSON** button, or `make seed-db`).
For *Sample JSON*, use **Synthetic organization** to switch among the profiles in `organizations.json`.

```bash
make api     # http://localhost:8000/docs   - MCP at http://localhost:8000/mcp
make mcp     # stdio MCP server
make test    # 15 tests: repos, services, REST, MCP, auth, Lambda handler
```

Use your own data: `transactions.json` = list of
`{transaction_id, account_id, side: credit|debit, amount, currency, operation_type, label, counterparty_name,
counterparty_country, emitted_at, status, category, is_fraud?}`. Add `is_fraud` labels and the supervised model switches on automatically.

## 2. MCP tools 

`get_organization` · `list_bank_accounts` · `list_cash_flow_categories` · `list_transactions`
(`side`, `emitted_at_from/to`, `category`, `min_amount`, `page`, `per_page`, `sort_by`) · `get_cash_flow_summary` ·
`list_recurring_payments` · `forecast_cash_flow` · `scan_for_fraud` · `explain_fraud_score` · `get_fraud_model_info`

Agent playbooks live in [`skills/`](skills/README.md): `fraud-triage`, `cashflow-health`, `find-savings`.

## 3. Fraud engine

Deterministic (fixed seeds), features use only information available at each transaction's time.

1. **Rules** (explainable, additive): amount z-score vs account history, card-testing bursts, velocity, first-time large counterparty,
   high-risk country (`BANK_HIGH_RISK_COUNTRIES`), foreign counterparty, night activity, round-amount transfers,
   **inflow structuring** (credits just under 10k) and **rapid pass-through** (credit then debit of ~the same amount within 24 h).
2. **Isolation Forest** on the same features for multivariate outliers.
3. **Gradient boosting** when `is_fraud` labels exist; scores for labelled rows are **out-of-fold**, evaluation is reported in the UI / `get_fraud_model_info`.

`risk_score` 0-100 -> `low <40 · medium · high ≥60 · critical ≥80`; alert threshold default 60 (`BANK_FRAUD_ALERT_THRESHOLD`).
Every alert carries reason codes. The shipped metrics are on **synthetic data and optimistic**; validate on your own labelled history before trusting it.
![alt text](image-2.png)
![alt text](image-3.png)
## 4. Deploy to AWS (Lambda + API Gateway + CloudFront + S3)

```
Users / MCP clients ─▶ CloudFront ─(X-Origin-Verify)─▶ API Gateway (HTTP API) ─▶ Lambda container (FastAPI+MCP) ─▶ S3 JSON  |  RDS via DATABASE_URL
```

One-off:
```bash
aws cloudformation deploy --stack-name bankmcp-github-oidc --template-file deploy/aws/github-oidc-role.yaml \
  --capabilities CAPABILITY_NAMED_IAM --parameter-overrides GitHubRepo=<owner>/<repo>
```
GitHub repo -> Settings: environment **production**; secrets `AWS_DEPLOY_ROLE_ARN` (stack output), `BANK_API_KEY`, `BANK_ORIGIN_VERIFY`
(both ≥16 random chars), optional `BANK_DATABASE_URL`; optional variable `SEED_SAMPLE_DATA=true` for the first deploy.
Push to `main`: `.github/workflows/ci-cd.yml` runs ruff + pytest, `sam build`, `sam deploy` (eu-west-3), then smoke-tests
`/health`, `/api/v1/accounts` and MCP `tools/list` **through CloudFront**. Manual: `make deploy`.

Then:
```bash
# Streamlit (still local) now talks to AWS - no code change
BANK_BACKEND_MODE=api BANK_API_BASE_URL=https://dxxxx.cloudfront.net BANK_API_KEY=... streamlit run streamlit_app.py
# MCP clients
claude mcp add --transport http bank https://dxxxx.cloudfront.net/mcp --header "X-API-Key: $BANK_API_KEY"
```
Hosting the UI on AWS too: `deploy/aws/Dockerfile.streamlit` (App Runner / Fargate), behind ALB + Cognito/OIDC.

**Security notes.** CloudFront caching is disabled (banking data). Direct API Gateway calls are rejected (403) without the origin secret.
All routes (incl. `/mcp`) need the API key except `/health`. Attach a WAF via `WebAclArn`. For production move the two secrets to
Secrets Manager / SSM, replace the shared key with real auth (Cognito/OAuth), tighten the deploy role, and use RDS Proxy for Postgres.
Free-text fields from counterparties are sanitised (control chars stripped, length capped) and flagged as untrusted in MCP instructions.

## 5. Layout

```
bankmcp/  config · models · container · client · mcp_server
  repositories/  base (Protocol) · json_repo (local/S3) · sql_repo · factory
  services/      transactions · cashflow · fraud · fraud_features
  api/           main · security · deps · routes/{system,transactions,cashflow,fraud}
  ui/app.py      Streamlit
deploy/aws/      template.yaml (SAM+CloudFront) · Dockerfile · lambda_handler.py · github-oidc-role.yaml
skills/          SKILL.md playbooks      scripts/  generate_sample_data · seed_db
```

## Notes

- `mcp>=1.12,<2`: mcp 2.x renamed `FastMCP` to `MCPServer`.
- Lambda builds the app per invocation: Mangum runs the ASGI lifespan on every call and MCP's session manager can only start once per instance.
  Models and data are cached at module level, so warm invocations stay fast; cold start fits the fraud model (~1-2 s).
- "Credit / debit" is modelled as transaction side; *cash inflow* = credits, *outflow* = debits.
