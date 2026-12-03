PYTHON ?= python3
PY ?= .venv/bin/python

.PHONY: setup brief audit test test-all lint fmt extract classify eval eval-live verify-demo markup-demo dev demo app web web-dev clean

ARTWORK ?= data/artwork.pdf
SPEC ?= data/spec.xlsx

setup:
	$(PYTHON) -m venv .venv
	$(PY) -m pip install -q --upgrade pip
	$(PY) -m pip install -q -e ".[dev]"
	.venv/bin/pre-commit install
	@test -f .env || echo "NOTE: copy .env.example to .env and fill in your keys"

test:
	$(PY) -m pytest -q

# includes the slow tests
test-all:
	$(PY) -m pytest -q -m ""

lint:
	.venv/bin/ruff check .
	.venv/bin/ruff format --check .

fmt:
	.venv/bin/ruff check --fix .
	.venv/bin/ruff format .

# Phase 1: artwork PDF -> data/out/pack_model.json + pack_debug.png + printed summary
extract:
	$(PY) -W ignore -m esko_brief.extract $(ARTWORK) --spec $(SPEC) --out data/out

eval:
	$(DEMO_ENV) $(PY) -W ignore eval/run_eval.py --out data/out

# One live run with your Gemini key (.env): scores holdout 3 and freezes its first complete run.
eval-live:
	LLM_PROVIDER=gemini $(PY) -W ignore eval/run_eval.py --out data/out

# C4: Streamlit UI. demo reads the LLM cache only and first writes the sample exports (C5).
EMAIL ?= data/email.txt
UI = $(PY) -W ignore -m streamlit run esko_brief/ui/app.py

dev:
	$(UI)

# The web app: FastAPI serving the React build in web/dist on http://localhost:8000
app:
	$(PY) -m esko_brief.api

# Rebuild the React frontend after editing web/src (needs Node 18+). The build is committed, so running needs no Node.
web:
	cd web && npm install && npm run build

# React dev server with hot reload on http://localhost:5173 (run `make app` alongside for the API)
web-dev:
	cd web && npm run dev

# the committed cache holds Gemini answers, so demo and eval do not depend on .env
DEMO_ENV = OFFLINE=1 LLM_PROVIDER=gemini

demo:
	$(DEMO_ENV) $(PY) -W ignore -m esko_brief.export $(ARTWORK) --email $(EMAIL) --spec $(SPEC) --out data/out
	$(DEMO_ENV) $(UI)

verify-demo:
	$(DEMO_ENV) $(PY) -W ignore -m esko_brief.verify $(ARTWORK) --demo-v2 --email $(EMAIL) --spec $(SPEC) --answers data/demo/answers.yaml --out data/out

markup-demo:
	$(DEMO_ENV) $(PY) -W ignore -m esko_brief.export --demo-markup --spec $(SPEC) --out data/out

# Keeps cache/llm (the LLM response cache is needed for offline demos).
clean:
	rm -rf .pytest_cache .ruff_cache data/out
	find . -name __pycache__ -type d -not -path "./.venv/*" -prune -exec rm -rf {} +

# Phase 2: classified elements + content-sheet diff -> data/out/elements.json, spec_diff.json, classify_summary.txt
classify:
	$(PY) -W ignore -m esko_brief.classify $(ARTWORK) --spec $(SPEC) --out data/out

# Phase 3: findings on the current artwork -> data/out/findings.json, audit_summary.txt, audit_debug.png
audit:
	$(PY) -W ignore -m esko_brief.audit $(ARTWORK) --spec $(SPEC) --out data/out

# Phase 4: email -> revision brief. ANSWERS=file.yaml applies answers.
brief:
	$(PY) -W ignore -m esko_brief.brief $(ARTWORK) --email $(EMAIL) --spec $(SPEC) --out data/out $(if $(ANSWERS),--answers $(ANSWERS))
