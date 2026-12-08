.PHONY: install data seed-db ui api mcp test lint sam-build deploy

install:       ## local dev install
	pip install -r requirements-dev.txt

data:          ## (re)generate deterministic sample JSON
	python scripts/generate_sample_data.py

seed-db:       ## load sample JSON into BANK_DATABASE_URL (sqlite by default)
	python scripts/seed_db.py

ui:            ## Streamlit UI (local, in-process services)
	streamlit run streamlit_app.py

api:           ## FastAPI + MCP over HTTP on :8000  (MCP at /mcp)
	uvicorn bankmcp.api.main:app --reload --port 8000

mcp:           ## MCP over stdio (Claude Desktop / Claude Code)
	python -m bankmcp.mcp_server

test:
	pytest -q

lint:
	ruff check .

sam-build:
	sam build -t deploy/aws/template.yaml

deploy: sam-build
	sam deploy --guided
