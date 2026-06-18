# Expense-Approval Agent — Developer Makefile
#
# Prerequisites:
#   • GNU Make  (winget install GnuWin32.Make  OR  choco install make)
#   • .env file with GOOGLE_API_KEY=<your key>  (already created by setup)
#
# Quickstart:
#   make install
#   make playground        → open http://127.0.0.1:8000 in your browser

.DEFAULT_GOAL := help
.PHONY: help install playground service run lint test clean generate-traces grade

# ── Python interpreter ─────────────────────────────────────────────────────
# Uses the project virtual-environment Python directly so we don't rely
# on the trampoline .exe files that Windows security policy blocks.
PYTHON  := .venv/Scripts/python.exe
ADK     := $(PYTHON) run_adk.py
AGENTS_CLI := C:\Users\tulas\AppData\Local\Programs\Python\Python314\Scripts\agents-cli.exe

# ── Targets ────────────────────────────────────────────────────────────────

help:
	@echo.
	@echo   Expense-Approval Agent — available targets
	@echo   ------------------------------------------
	@echo   make install      Install all runtime dependencies into .venv
	@echo   make playground   Launch ADK web UI at http://127.0.0.1:8000
	@echo   make service      Launch ambient FastAPI service at http://127.0.0.1:8080
	@echo   make run          Run expense_agent interactively in the terminal
	@echo   make test         Run pytest unit tests
	@echo   make lint         Check code with ruff (if installed)
	@echo   make clean        Remove .venv and __pycache__ trees
	@echo.

# Install dependencies using the venv Python's pip (bypasses uv trampolines).
install:
	$(PYTHON) -m pip install -e .[dev] --quiet
	@echo Done. Run: make playground OR make service

# Launch the ADK web playground.
# Serves ALL agent packages found under the project root.
# expense_agent is auto-discovered because it contains __init__.py + agent.py.
playground:
	$(ADK) web . --port 8000

# Launch the ambient backend FastAPI service on port 8080.
service:
	$(PYTHON) -m uvicorn expense_agent.fast_api_app:app --host 0.0.0.0 --port 8080

# Interactive CLI mode — useful for quick smoke-tests without a browser.
run:
	$(ADK) run expense_agent

# Unit tests (requires pytest, installed via dev extras).
test:
	$(PYTHON) -m pytest tests/ -v

# Optional linting (ruff must be pip-installed separately).
lint:
	$(PYTHON) -m ruff check expense_agent/

# Generate trace files from basic dataset scenarios
generate-traces:
	$(PYTHON) tests/eval/generate_traces.py

# Grade traces using custom evaluation metrics
grade:
	$(PYTHON) tests/eval/grade_traces.py

# Remove generated artefacts.
clean:
	if exist .venv rmdir /s /q .venv
	for /r %%d in (__pycache__) do if exist "%%d" rmdir /s /q "%%d"
	@echo Cleaned.
