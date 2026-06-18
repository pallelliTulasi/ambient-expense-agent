"""
Expense-approval Workflow — graph definition.

Edge syntax (ADK 2.2.0, verified from installed _graph.py):
  Unconditional chain:  (A, B, C)                    → A→B, B→C
  Conditional fork:     (A, {"r1": B, "r2": C})      → A→B [route="r1"], A→C [route="r2"]

Updated graph with security checkpoint:

                     __START__
                         │
                    parse_event          decode Pub/Sub / plain JSON
                         │
                    route_expense        Python threshold — no LLM
                         │
           ┌─────────────┴──────────────────┐
     "auto_approve"                     "review"
           │                                │
  auto_approve_expense           security_checkpoint   ← NEW
  (terminal)                               │
                             ┌─────────────┴─────────────┐
                         "clean"                    "injection"
                             │                           │
                       llm_risk_review            (synthetic risk +
                       (model call)                security flag set)
                             │                           │
                             └──────────┬────────────────┘
                                   hitl_decision        RequestInput pause
                                        │
                                  record_outcome        write final record

Key property of the injection path:
  security_checkpoint builds a synthetic RiskAssessment (risk_level="high")
  and outputs it directly so hitl_decision receives the same dict shape it
  would get from llm_risk_review. No special-casing needed in hitl_decision.
"""

from google.adk.apps import App, ResumabilityConfig
from google.adk.workflow import Workflow

from .nodes import (
    auto_approve_expense,
    hitl_decision,
    llm_risk_review,
    parse_event,
    record_outcome,
    route_expense,
    security_checkpoint,
)

# ── Graph assembly ─────────────────────────────────────────────────────────
root_agent = Workflow(
    name="expense_approval_workflow",
    description=(
        "Ambient expense-approval agent with security controls. "
        "All expenses pass through a security checkpoint (PII scrub + injection detection) first. "
        "Clean expenses under threshold are auto-approved, while larger clean ones pass through LLM "
        "risk review and a human approval gate. Prompt injections are routed directly to human review."
    ),
    edges=[
        # ── Ingestion and security checks (unconditional) ──────────────────
        ("START", parse_event, security_checkpoint),

        # ── Security fork ─────────────────────────────────────────────────
        # "clean"     → route to dollar-amount check
        # "injection" → synthetic RiskAssessment goes straight to human gate,
        #               LLM is never called
        (
            security_checkpoint,
            {
                "clean":     route_expense,
                "injection": hitl_decision,
            },
        ),

        # ── Dollar-amount fork ────────────────────────────────────────────
        (
            route_expense,
            {
                "auto_approve": auto_approve_expense,   # < threshold, done
                "review":       llm_risk_review,        # ≥ threshold, LLM risk review
            },
        ),

        # ── Review branch chain (unconditional) ───────────────────────────
        # llm_risk_review → hitl_decision comes from this chain.
        # hitl_decision → record_outcome is shared by both the clean path
        # (after LLM review) and the injection path (direct from checkpoint).
        (llm_risk_review, hitl_decision, record_outcome),
    ],
)

# ── App wrapper ────────────────────────────────────────────────────────────
app = App(
    name="expense_agent",
    root_agent=root_agent,
    resumability_config=ResumabilityConfig(is_resumable=True),
)
