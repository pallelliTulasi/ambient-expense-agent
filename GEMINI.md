# ambient-expense-agent — Gemini AI IDE Guidance

## Project Overview
This is an ADK (Agent Development Kit) agent project for ambient expense tracking.
The agent listens to natural language and helps users record and review expenses.

## Key Files
- `app/agent.py` — Root agent: edit instruction, model, and tools here
- `app/tools.py` — Custom tool functions: add new capabilities here
- `.env` — Your environment variables (copy from `.env.example`)

## Development Commands
```bash
uv run adk run app              # Run agent in terminal
uv run adk web                  # Launch ADK web playground
uv run pytest                   # Run tests
```

## Coding Guidelines
- Keep `app/__init__.py` and the `App(name="app")` unchanged
- Tool function docstrings are used by the LLM — keep them clear and accurate
- Do NOT assert on exact LLM output in tests — use evals for that
- Replace the in-memory `_expenses` list in `tools.py` with a real DB for production
