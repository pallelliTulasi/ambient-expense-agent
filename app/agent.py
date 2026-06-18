"""
ambient-expense-agent — ADK 2.0 graph Workflow implementation.

Graph topology:
    START
      │
      ▼
  extract_expense          ← LlmAgent: parse natural-language input into structured data
      │
      ▼
  confirm_with_user        ← HITL: yield RequestInput, wait for user approval
      │
      ├──► (approved) → record_expense → summarise → END
      │
      └──► (rejected) → cancel → END

Requires google-adk >= 2.0.0a0
"""

from __future__ import annotations

# pyrefly: ignore [missing-import]
from pydantic import BaseModel, Field

# pyrefly: ignore [missing-import]
from google.adk.agents import LlmAgent
# pyrefly: ignore [missing-import]
from google.adk.agents.context import Context
# pyrefly: ignore [missing-import]
from google.adk.events.event import Event
# pyrefly: ignore [missing-import]
from google.adk.events.request_input import RequestInput
# pyrefly: ignore [missing-import]
from google.adk.workflow import Workflow
# pyrefly: ignore [missing-import]
from google.genai import types

from .tools import record_expense, list_expenses, summarize_expenses

# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

VALID_CATEGORIES = [
    "Food", "Transport", "Shopping",
    "Entertainment", "Health", "Utilities", "Other",
]


class ExpenseCandidate(BaseModel):
    """Structured expense extracted from user input."""
    amount: float = Field(description="Expense amount in USD (positive number).")
    category: str = Field(
        description=f"One of: {', '.join(VALID_CATEGORIES)}."
    )
    description: str = Field(description="Short label for the expense.")
    found: bool = Field(
        description="True if an expense was mentioned; False if none detected."
    )


class RecordResult(BaseModel):
    """Result of recording an expense."""
    success: bool
    message: str


# ---------------------------------------------------------------------------
# Node 1: LlmAgent — extract structured expense from free-form text
# ---------------------------------------------------------------------------

extract_expense = LlmAgent(
    name="extract_expense",
    model="gemini-2.0-flash",
    instruction="""
You are an expense-parsing assistant.
Read the user's message and extract any expense mentioned.

Rules:
- Set found=True only when an actual monetary expense is mentioned.
- Convert amounts to USD (numbers only, no currency symbols).
- Pick the closest category from: Food, Transport, Shopping,
  Entertainment, Health, Utilities, Other.
- Keep the description concise (≤ 8 words).
- If no expense is mentioned, set found=False and use zero/empty for
  the other fields.
""",
    output_schema=ExpenseCandidate,
    output_key="expense_candidate",   # also stored in ctx.state
)


# ---------------------------------------------------------------------------
# Node 2: HITL — show parsed expense and ask for confirmation
# ---------------------------------------------------------------------------

async def confirm_with_user(ctx: Context, node_input: dict) -> None:
    """
    Human-in-the-loop node.

    First invocation  → yields RequestInput (pauses the workflow).
    Resume invocation → reads the user's reply from ctx.resume_inputs.
    """
    candidate = ExpenseCandidate(**node_input)

    # If no expense was detected, skip confirmation entirely.
    if not candidate.found:
        yield Event(
            output={"approved": False, "reason": "no_expense"},
            content=types.Content(
                role="model",
                parts=[types.Part.from_text(
                    text="I didn't catch an expense in that message. "
                         "Try something like 'I spent $12 on coffee'."
                )],
            ),
        )
        return

    # First pass: ask the user.
    if "confirm_expense" not in ctx.resume_inputs:
        summary = (
            f"💳 I found an expense:\n"
            f"  • Amount:   ${candidate.amount:.2f}\n"
            f"  • Category: {candidate.category}\n"
            f"  • Note:     {candidate.description}\n\n"
            f"Type **yes** to record it, or anything else to cancel."
        )
        yield RequestInput(interrupt_id="confirm_expense", message=summary)
        return

    # Resumed: read the user's answer.
    answer: str = ctx.resume_inputs["confirm_expense"]
    approved = answer.strip().lower() in {"yes", "y", "ok", "sure", "confirm"}

    yield Event(
        output={"approved": approved, "candidate": candidate.model_dump()},
        route="approved" if approved else "rejected",
    )


# ---------------------------------------------------------------------------
# Node 3a: record the expense (approved branch)
# ---------------------------------------------------------------------------

def do_record_expense(ctx: Context, node_input: dict) -> Event:
    """Call the tools.record_expense function and surface the result."""
    candidate_data = node_input.get("candidate", {})
    result = record_expense(
        amount=candidate_data["amount"],
        category=candidate_data["category"],
        description=candidate_data["description"],
    )
    msg = (
        f"✅ Recorded ${candidate_data['amount']:.2f} "
        f"({candidate_data['category']}) — {candidate_data['description']}."
        if result.get("success")
        else f"❌ Could not record: {result.get('error', 'unknown error')}"
    )
    return Event(
        output=RecordResult(success=bool(result.get("success")), message=msg).model_dump(),
        content=types.Content(
            role="model",
            parts=[types.Part.from_text(text=msg)],
        ),
    )


# ---------------------------------------------------------------------------
# Node 3b: inform the user the expense was cancelled
# ---------------------------------------------------------------------------

def cancel_expense(node_input: dict) -> Event:
    """User declined — acknowledge and exit."""
    return Event(
        output={"cancelled": True},
        content=types.Content(
            role="model",
            parts=[types.Part.from_text(
                text="No problem — expense was not recorded."
            )],
        ),
    )


# ---------------------------------------------------------------------------
# Node 4: optional spending summary after a successful record
# ---------------------------------------------------------------------------

def show_summary(ctx: Context, node_input: dict) -> Event:
    """Show a quick spending summary after each successful recording."""
    summary = summarize_expenses()
    if "grand_total" in summary:
        lines = [f"📊 Running total: **${summary['grand_total']:.2f}**"]
        for cat, info in summary.get("breakdown", {}).items():
            lines.append(f"  • {cat}: ${info['total']:.2f} ({info['count']} items)")
        text = "\n".join(lines)
    else:
        text = summary.get("message", "No expenses recorded yet.")

    return Event(
        output={"summary_shown": True},
        content=types.Content(
            role="model",
            parts=[types.Part.from_text(text=text)],
        ),
    )


# ---------------------------------------------------------------------------
# Assemble the graph Workflow
# ---------------------------------------------------------------------------

root_agent = Workflow(
    name="ambient_expense_agent",
    description=(
        "Listens for expense mentions in natural language, confirms with the "
        "user before recording (human-in-the-loop), then shows a running total."
    ),
    edges=[
        # Entry point → extraction
        ("START", extract_expense),

        # Extraction → HITL confirmation
        (extract_expense, confirm_with_user),

        # Approved and Rejected branches using dictionary routing
        (
            confirm_with_user,
            {
                "approved": do_record_expense,
                "rejected": cancel_expense,
            },
        ),
        (do_record_expense, show_summary),
    ],
)
