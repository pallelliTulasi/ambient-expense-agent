"""
Pydantic schemas shared across all nodes.

ADK 2.0 best practice: always use typed schemas for node I/O,
LlmAgent output_schema, and state values — never raw dicts.
"""

from __future__ import annotations

from typing import Literal, Optional
# pyrefly: ignore [missing-import]
from pydantic import BaseModel, Field


class Expense(BaseModel):
    """Structured expense record, parsed from the incoming event payload."""
    amount: float = Field(description="Expense amount in USD.")
    submitter: str = Field(description="Name or ID of the person submitting.")
    category: str = Field(description="Expense category (Travel, Food, Software, etc.).")
    description: str = Field(description="Short free-text description.")
    date: str = Field(description="Expense date in YYYY-MM-DD format.")


class RiskAssessment(BaseModel):
    """
    Structured output from the LLM risk-review node.

    Setting output_schema on the LlmAgent forces structured JSON output
    and ensures downstream function nodes receive a typed dict, not
    types.Content (which causes serialisation failures).
    """
    risk_level: Literal["low", "medium", "high"] = Field(
        description="Overall risk classification."
    )
    risk_factors: list[str] = Field(
        description="Specific concerns identified. Empty list if none."
    )
    recommendation: str = Field(
        description="One-sentence recommendation for the human reviewer."
    )


class ApprovalRecord(BaseModel):
    """Final record written after every expense is processed."""
    expense: dict
    decision: Literal["approved", "rejected", "auto_approved"]
    decided_by: Literal["system", "human_reviewer"]
    risk_assessment: Optional[dict] = None
    timestamp: str
    # Security audit trail — populated whenever security_checkpoint runs
    security_flag: Optional[str] = None          # e.g. "injection_detected"
    redacted_fields: list[str] = Field(default_factory=list)  # ["ssn", "credit_card"]
