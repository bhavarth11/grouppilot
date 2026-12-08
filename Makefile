# Local dev without Docker. Needs uv and Node 22.
.PHONY: setup seed mock api web test lint contracts demo mcp

setup:
	uv sync
	cd web && npm install

seed:
	uv run python -m grouppilot.core.seed

mock:
	uv run uvicorn tbo_mock.app:app --port 8001 --reload

api: seed
	uv run uvicorn grouppilot.main:app --port 8000 --reload

web:
	cd web && npm run dev

test:
	uv run pytest -q

lint:
	uv run ruff check .

contracts:
	uv run python scripts/export_contracts.py

# GroupPilot's read and propose tools for other bots, over stdio. Approvals still happen only in the web app.
mcp:
	uv run python -m grouppilot.mcp

# Reset the mock and reload both trips: run before every demo take.
demo:
	curl -s -X POST localhost:8001/sim/reset && echo
	uv run python -m grouppilot.core.seed
