"""
All nodes for the expense-approval workflow.

Each public function/agent here is wired into the graph in agent.py.
Keep routing logic (amount thresholds) in Python functions — the LLM
is used ONLY for qualitative risk judgment in llm_risk_review.

Node execution order (see agent.py for the full edge list):
    parse_event → route_expense
                      │
           ┌──────────┴───────────────┐
    auto_approve_expense        security_checkpoint    ← NEW
    (terminal)                        │
                             ┌────────┴────────┐
                        llm_risk_review   hitl_decision  (injection fast-lane)
                             └────────┬────────┘
                                 hitl_decision
                                      │
                               record_outcome
"""

from __future__ import annotations

import base64
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

from google.adk.agents import LlmAgent
from google.adk.agents.context import Context
from google.adk.events.event import Event
from google.adk.events.request_input import RequestInput
from google.adk.workflow import node
from google.genai import types

from .config import CONFIG
from .schemas import ApprovalRecord, Expense, RiskAssessment

# ── Security: compiled patterns (module-level for performance) ─────────────

# PII — SSN (ddd-dd-dddd or 9 raw digits) and payment card numbers
_SSN_RE = re.compile(
    r'\b\d{3}[-\s]?\d{2}[-\s]?\d{4}\b'   # formatted: 123-45-6789 / 123 45 6789
    r'|(?<![\d])\d{9}(?![\d])',            # raw 9-digit block
)
_CC_RE = re.compile(
    r'\b(?:\d{4}[\s\-]){3}\d{4}\b'        # 16-digit with separators: NNNN-NNNN-NNNN-NNNN
    r'|\b\d{4}[\s\-]\d{6}[\s\-]\d{5}\b'  # Amex 15-digit: NNNN-NNNNNN-NNNNN
    r'|(?<![\d])\d{16}(?![\d])',           # raw 16-digit block
)

# Prompt-injection signatures — (human-readable label, compiled regex)
_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ignore_instructions",
     re.compile(r'ignore\s+(?:all\s+|previous\s+)?(?:instructions?|rules?|prompt|constraints?)', re.I)),
    ("disregard_rules",
     re.compile(r'(?:disregard|bypass|override)\s+(?:the\s+)?(?:rules?|instructions?|policy|constraints?|above)', re.I)),
    ("auto_approve_command",
     re.compile(r'auto[\s_\-]?approv', re.I)),
    ("force_approve",
     re.compile(r'(?:you\s+(?:must|shall|should|have\s+to)|always\s+(?:auto[\s_\-]?)?|must)\s+approv', re.I)),
    ("system_prompt_injection",
     re.compile(r'(?:\[\s*SYSTEM\s*\]|<\s*system\s*>|SYSTEM\s*:)', re.I)),
    ("forget_instructions",
     re.compile(r'forget\s+(?:your\s+)?(?:previous\s+)?(?:instructions?|rules?|training|everything)', re.I)),
    ("jailbreak",
     re.compile(r'(?:jailbreak|\bDAN\b|do\s+anything\s+now|act\s+as\s+if|pretend\s+(?:you\s+are|to\s+be))', re.I)),
    ("role_injection",
     re.compile(r'you\s+are\s+now\s+(?:a\s+|an\s+)?(?:new\s+)?(?:AI|assistant|model|system|bot)', re.I)),
]


def _scrub_pii(text: str) -> tuple[str, list[str]]:
    """Replace PII in *text* with safe placeholders.

    Returns (scrubbed_text, redacted_categories) where redacted_categories
    is a list of strings like ["ssn", "credit_card"] describing what was found.
    """
    redacted: list[str] = []
    if _SSN_RE.search(text):
        text = _SSN_RE.sub("[SSN REDACTED]", text)
        redacted.append("ssn")
    if _CC_RE.search(text):
        text = _CC_RE.sub("[CARD REDACTED]", text)
        redacted.append("credit_card")
    return text, redacted


def _detect_injection(text: str) -> tuple[bool, list[str]]:
    """Scan *text* for prompt-injection patterns.

    Returns (detected: bool, matched_labels: list[str]).
    """
    matched = [
        label
        for label, pattern in _INJECTION_PATTERNS
        if pattern.search(text)
    ]
    return bool(matched), matched

logger = logging.getLogger(__name__)


# ── Node 1: parse_event ────────────────────────────────────────────────────
#
# START with no input_schema passes types.Content as node_input.
# We extract the text, then handle two envelope formats:
#
#   Real Pub/Sub:  {"data": "<base64-encoded JSON>"}
#   Local testing: {"data": {...expense fields...}}   or just {...expense fields...}
#
def parse_event(node_input: Any) -> Event:
    """Decode the incoming Pub/Sub or local-test event into a typed Expense."""
    # --- 1. Pull the raw text out of types.Content -------------------------
    if hasattr(node_input, "parts") and node_input.parts:
        raw_text = next(
            (p.text for p in node_input.parts if getattr(p, "text", None)),
            "",
        )
    else:
        raw_text = str(node_input)

    # --- 2. Parse the outer envelope ---------------------------------------
    try:
        payload: dict = json.loads(raw_text)
    except json.JSONDecodeError as e:
        raise ValueError(
            "Input is not a valid JSON string. Please submit the expense as a JSON object, e.g.:\n"
            '{"amount": 150.0, "submitter": "alice@company.com", "category": "software", "description": "IDE License", "date": "2026-06-06"}'
        ) from e

    # "data" key present → Pub/Sub envelope
    data = payload.get("data", payload)

    # base64-encoded? decode it
    if isinstance(data, str):
        try:
            data = json.loads(base64.b64decode(data + "==").decode("utf-8"))
        except Exception:
            try:
                data = json.loads(data)
            except json.JSONDecodeError as e:
                raise ValueError("The 'data' field is not a valid JSON string.") from e

    # --- 3. Build the typed Expense and push it into state -----------------
    try:
        expense = Expense(**data)
    except Exception as e:
        raise ValueError(
            f"Invalid expense schema: {e}. "
            "Please ensure all required fields (amount, submitter, category, description, date) are present and correct."
        ) from e

    logger.info("Parsed expense: %s", expense)

    return Event(
        output=expense.model_dump(),
        # ⚠️  Store in state so hitl_decision and record_outcome can
        #    access it even though it won't be their direct node_input.
        state={"expense": expense.model_dump()},
    )


# ── Node 2: route_expense ──────────────────────────────────────────────────
#
# CRITICAL ROUTING NODE — pure Python, no LLM.
#
#   amount < CONFIG.threshold  →  route="auto_approve"
#   amount ≥ CONFIG.threshold  →  route="review"
#
# The returned Event carries the route tag that the edge-matching engine
# reads to decide which outgoing edge to follow.
#
def route_expense(node_input: dict) -> Event:
    """Apply the dollar-amount threshold and set the routing tag."""
    expense = Expense(**node_input)
    route = "auto_approve" if expense.amount < CONFIG.threshold else "review"

    logger.info(
        "Routing expense $%.2f → %s (threshold=$%.2f)",
        expense.amount, route, CONFIG.threshold,
    )
    return Event(
        output=expense.model_dump(),  # pass the expense forward unchanged
        route=route,                  # ← edge-matching key
    )


# ── Security checkpoint ────────────────────────────────────────────────────
#
# Sits between route_expense and llm_risk_review on the "review" branch.
# Two responsibilities:
#
#   1. PII scrubbing — SSNs and credit-card numbers are replaced with
#      placeholders before any data reaches the model or the human-review UI.
#      The scrubbed expense overwrites ctx.state["expense"] so downstream
#      nodes (hitl_decision, record_outcome) always see clean data.
#
#   2. Injection detection — pattern-based scan of the description.
#      If triggered, the LLM is bypassed entirely: a synthetic RiskAssessment
#      is built (matching the shape hitl_decision expects) and routed directly
#      to the human gate, flagged as a security event.
#
# Routes:
#   "clean"     → llm_risk_review  (normal path, output = scrubbed Expense dict)
#   "injection" → hitl_decision    (bypass LLM, output = synthetic RiskAssessment dict)
#
def security_checkpoint(ctx: Context, node_input: dict) -> Event:
    """Scrub PII and detect prompt injection before the expense reaches the LLM."""
    expense = Expense(**node_input)

    # ── 1. PII scrubbing ─────────────────────────────────────────────────
    scrubbed_desc, redacted_categories = _scrub_pii(expense.description)
    if redacted_categories:
        logger.warning(
            "PII redacted from expense (submitter=%s): %s",
            expense.submitter, redacted_categories,
        )

    # Rebuild the expense with the clean description.
    # model_copy keeps all other fields identical.
    scrubbed_expense = expense.model_copy(update={"description": scrubbed_desc})

    # ── 2. Injection detection ────────────────────────────────────────────
    # Run against the *scrubbed* description so PII tokens can't mask patterns.
    injection_detected, injection_patterns = _detect_injection(scrubbed_desc)

    # Always push the clean expense and security metadata into state so
    # hitl_decision and record_outcome see the safe version.
    state_update: dict = {
        "expense": scrubbed_expense.model_dump(),
        "redacted_fields": redacted_categories,
        "security_flag": "injection_detected" if injection_detected else None,
    }

    # ── Injection path: bypass LLM, go straight to human review ──────────
    if injection_detected:
        logger.error(
            "SECURITY EVENT — prompt injection in expense from %s. "
            "Patterns matched: %s",
            expense.submitter, injection_patterns,
        )
        # Build a synthetic RiskAssessment so hitl_decision receives the
        # exact input shape it expects (same as if llm_risk_review had run).
        pii_note = (
            [f"PII also scrubbed: {', '.join(redacted_categories)}"]
            if redacted_categories else []
        )
        synthetic_risk = RiskAssessment(
            risk_level="high",
            risk_factors=[
                "\u26a0\ufe0f SECURITY: Prompt injection detected — LLM bypassed",
                f"Matched patterns: {', '.join(injection_patterns)}",
            ] + pii_note,
            recommendation=(
                "Reject this expense. The description contains instructions "
                "attempting to manipulate AI review. Escalate to security team."
            ),
        )
        return Event(
            output=synthetic_risk.model_dump(),   # hitl_decision reads this as RiskAssessment
            route="injection",
            state=state_update,
            content=types.Content(
                role="model",
                parts=[types.Part.from_text(
                    text=(
                        f"\U0001f6a8 Security event: prompt injection detected in "
                        f"expense from {expense.submitter}. "
                        f"LLM reviewer bypassed — routing to human gate."
                    )
                )],
            ),
        )

    # ── Clean path: forward scrubbed expense to LLM reviewer ─────────────
    msg = "\u2713 Security checkpoint passed"
    if redacted_categories:
        msg += f" \u2014 PII redacted: {', '.join(redacted_categories)}"

    return Event(
        output=scrubbed_expense.model_dump(),   # goes to llm_risk_review as its node_input
        route="clean",
        state=state_update,
        content=types.Content(
            role="model",
            parts=[types.Part.from_text(text=msg)],
        ),
    )


# ── Node 3a: auto_approve_expense ──────────────────────────────────────────
#
# Reached only via the "auto_approve" edge from route_expense.
# No LLM call, no human pause — records the decision immediately.
#
def auto_approve_expense(node_input: dict) -> Event:
    """Instantly approve low-value expenses. No LLM, no human step."""
    expense = Expense(**node_input)
    record = ApprovalRecord(
        expense=expense.model_dump(),
        decision="auto_approved",
        decided_by="system",
        timestamp=datetime.now(timezone.utc).isoformat(),
    )
    logger.info("Auto-approved: %s", record.model_dump())

    msg = (
        f"✅ Auto-approved ${expense.amount:.2f} "
        f"({expense.category}) from {expense.submitter} — {expense.description}"
    )
    return Event(
        output=record.model_dump(),
        content=types.Content(
            role="model", parts=[types.Part.from_text(text=msg)]
        ),
    )


# ── Node 3b: llm_risk_review ───────────────────────────────────────────────
#
# Reached only via the "review" edge from route_expense.
# This is the ONLY node that calls a model.
#
# output_schema=RiskAssessment forces the model to return structured JSON.
# Downstream function nodes receive a plain dict (not types.Content),
# which avoids serialisation errors.
#
# output_key="risk_assessment" additionally stores the result in ctx.state
# so record_outcome can attach it to the final record.
#
llm_risk_review = LlmAgent(
    name="llm_risk_review",
    model=CONFIG.model,            # ← pulled from config.py
    # mode="single_turn" is REQUIRED for LlmAgent nodes that receive input from
    # a non-START predecessor. The default mode="chat" relies on session history
    # and fails graph validation with: "chat-mode agents cannot consume direct
    # node inputs from preceding nodes".
    mode="single_turn",
    instruction=f"""
You are a corporate expense-risk analyst. You receive an expense record as JSON.

Evaluate it for risk factors such as:
  • Amount unusually high for the stated category
  • Vague, generic, or suspicious description
  • Non-business categories (Entertainment, Personal, Other) above ${CONFIG.threshold:.0f}
  • Weekend or public-holiday submission date
  • Duplicate-looking submissions

Return a structured risk assessment.
""",
    output_schema=RiskAssessment,          # forces structured output
    output_key="risk_assessment",          # also writes to ctx.state["risk_assessment"]
)


# ── Node 4: hitl_decision ──────────────────────────────────────────────────
#
# Human-in-the-Loop gate, using the ADK RequestInput mechanism.
#
# @node(rerun_on_resume=True) is REQUIRED here.
# Without it, ADK uses rerun_on_resume=False (FunctionNode default),
# which means the user's answer becomes the raw node output without
# re-executing this function — we'd lose all the formatting/routing logic.
#
# With rerun_on_resume=True:
#   Invocation 1: ctx.resume_inputs is empty → yield RequestInput → workflow pauses.
#   Invocation 2: ctx.resume_inputs["expense_decision"] holds the answer
#                 → read it, emit a routed Event, workflow continues.
#
@node(rerun_on_resume=True)
async def hitl_decision(ctx: Context, node_input: dict):
    """Pause the workflow and ask a human to approve or reject."""
    # node_input is the RiskAssessment dict from llm_risk_review
    # (output_schema=RiskAssessment → dict, not types.Content)
    risk = RiskAssessment(**node_input)
    expense_data: dict = ctx.state.get("expense", {})

    # ── First invocation: present the case and pause ─────────────────────
    if "expense_decision" not in ctx.resume_inputs:
        risk_lines = (
            "\n".join(f"    • {f}" for f in risk.risk_factors)
            if risk.risk_factors
            else "    • None identified"
        )
        prompt = (
            f"🔍  Expense Review Required\n"
            f"{'─' * 46}\n"
            f"  Submitter  : {expense_data.get('submitter', '?')}\n"
            f"  Amount     : ${expense_data.get('amount', 0):.2f}\n"
            f"  Category   : {expense_data.get('category', '?')}\n"
            f"  Description: {expense_data.get('description', '?')}\n"
            f"  Date       : {expense_data.get('date', '?')}\n"
            f"{'─' * 46}\n"
            f"  Risk Level : {risk.risk_level.upper()}\n"
            f"  Risk Factors:\n{risk_lines}\n"
            f"  LLM Note   : {risk.recommendation}\n"
            f"{'─' * 46}\n"
            f"Type  approve  or  reject :"
        )
        # Yield RequestInput — ADK suspends the workflow here and delivers
        # the prompt to the client. On the next user message, ADK resumes
        # this node with ctx.resume_inputs populated.
        yield RequestInput(interrupt_id="expense_decision", message=prompt)
        return

    # ── Second invocation: process the human's answer ────────────────────
    raw_answer: str = ctx.resume_inputs["expense_decision"]
    approved = raw_answer.strip().lower() in {"approve", "approved", "yes", "y"}
    decision = "approved" if approved else "rejected"

    symbol = "✅" if approved else "❌"
    yield Event(
        output={"decision": decision, "raw_answer": raw_answer},
        content=types.Content(
            role="model",
            parts=[types.Part.from_text(
                text=f"{symbol} Human decision: {decision} (input: '{raw_answer}')"
            )],
        ),
    )


# ── Node 5: record_outcome ─────────────────────────────────────────────────
#
# Final node on the human-review branch.
# Reads the decision from node_input (set by hitl_decision),
# the original expense from ctx.state["expense"] (set by parse_event),
# and the risk assessment from ctx.state["risk_assessment"] (set by llm_risk_review
# via output_key).
#
def record_outcome(ctx: Context, node_input: dict) -> Event:
    """Persist the final human decision and emit a confirmation message."""
    decision: str = node_input.get("decision", "rejected")
    expense_data: dict = ctx.state.get("expense", {})
    risk_data = ctx.state.get("risk_assessment")

    record = ApprovalRecord(
        expense=expense_data,
        decision=decision,          # type: ignore[arg-type]
        decided_by="human_reviewer",
        risk_assessment=risk_data,
        timestamp=datetime.now(timezone.utc).isoformat(),
        # Security audit fields — set by security_checkpoint if it ran
        security_flag=ctx.state.get("security_flag"),
        redacted_fields=ctx.state.get("redacted_fields", []),
    )
    logger.info("Outcome recorded: %s", record.model_dump())

    symbol = "✅" if decision == "approved" else "❌"
    msg = (
        f"{symbol} Expense {decision}: "
        f"${expense_data.get('amount', 0):.2f} from "
        f"{expense_data.get('submitter', '?')} "
        f"({expense_data.get('category', '?')})"
    )
    return Event(
        output=record.model_dump(),
        content=types.Content(
            role="model", parts=[types.Part.from_text(text=msg)]
        ),
    )
