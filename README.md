# ambient-expense-agent

An ambient expense tracking agent built with the [Google Agent Development Kit (ADK)](https://google.github.io/adk-docs/).

## Project Structure

```
ambient-expense-agent/
├── app/
│   ├── __init__.py       # App entry point
│   ├── agent.py          # Root agent definition
│   └── tools.py          # Custom tool functions
├── tests/
│   └── __init__.py
├── .env                  # Environment variables (not committed)
├── .env.example          # Example environment variables
├── pyproject.toml        # Project metadata and dependencies
└── README.md             # This file
```

## Getting Started

### 1. Install dependencies

```bash
uv sync
```

### 2. Configure environment

Copy `.env.example` to `.env` and fill in your values:

```bash
cp .env.example .env
```

### 3. Run the agent locally

```bash
uv run adk run app
```

Or launch the ADK web UI:

```bash
uv run adk web
```

## Development

### Run tests

```bash
uv run pytest
```

### Run with ADK CLI

```bash
uv run adk run app --input "I just spent $45 on lunch"
```

## Environment Variables

| Variable | Description |
|----------|-------------|
| `GOOGLE_CLOUD_PROJECT` | Your GCP project ID |
| `GOOGLE_CLOUD_LOCATION` | Region (e.g. `us-central1`) |
| `GOOGLE_GENAI_USE_VERTEXAI` | Set to `1` to use Vertex AI |
