"""
Configuration for the expense-approval workflow.

All tunable parameters live here. No magic numbers elsewhere.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    # Dollar threshold: expenses below this are auto-approved with no LLM involved.
    threshold: float = 100.0

    # Gemini model used ONLY for the LLM risk-review node.
    # gemini-3.1-flash-lite has active free-tier quota on AI Studio keys.
    model: str = "gemini-3.1-flash-lite"


# Module-level singleton — import this everywhere.
CONFIG = Config()
