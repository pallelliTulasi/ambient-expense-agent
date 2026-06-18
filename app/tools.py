"""
Custom tools for the ambient-expense-agent.

These tools allow the agent to record, list, and summarize expenses.
In a production setup, replace the in-memory store with a real database.
"""

import json
from datetime import datetime
from typing import Optional

# In-memory expense store (replace with a database in production)
_expenses: list[dict] = []

VALID_CATEGORIES = [
    "Food", "Transport", "Shopping", "Entertainment",
    "Health", "Utilities", "Other"
]


def record_expense(
    amount: float,
    category: str,
    description: str,
    date: Optional[str] = None,
) -> dict:
    """Record a new expense entry.

    Args:
        amount: The expense amount in USD.
        category: Expense category. Must be one of: Food, Transport, Shopping,
                  Entertainment, Health, Utilities, Other.
        description: A short description of the expense.
        date: Optional date in YYYY-MM-DD format. Defaults to today.

    Returns:
        A dict confirming the recorded expense with its assigned ID.
    """
    if category not in VALID_CATEGORIES:
        return {
            "error": f"Invalid category '{category}'. "
                     f"Valid categories: {', '.join(VALID_CATEGORIES)}"
        }

    if amount <= 0:
        return {"error": "Amount must be greater than 0."}

    expense_date = date or datetime.today().strftime("%Y-%m-%d")
    expense_id = len(_expenses) + 1

    expense = {
        "id": expense_id,
        "amount": round(amount, 2),
        "category": category,
        "description": description,
        "date": expense_date,
        "recorded_at": datetime.now().isoformat(),
    }
    _expenses.append(expense)

    return {
        "success": True,
        "message": f"Expense recorded successfully.",
        "expense": expense,
    }


def list_expenses(
    category: Optional[str] = None,
    limit: int = 10,
) -> dict:
    """List recorded expenses, optionally filtered by category.

    Args:
        category: Optional category to filter by (e.g. 'Food', 'Transport').
        limit: Maximum number of expenses to return (default 10).

    Returns:
        A dict containing the list of matching expenses and total count.
    """
    results = _expenses

    if category:
        if category not in VALID_CATEGORIES:
            return {
                "error": f"Invalid category '{category}'. "
                         f"Valid categories: {', '.join(VALID_CATEGORIES)}"
            }
        results = [e for e in results if e["category"] == category]

    # Return most recent first
    results = list(reversed(results))[:limit]

    return {
        "expenses": results,
        "total_shown": len(results),
        "total_recorded": len(_expenses),
    }


def summarize_expenses(category: Optional[str] = None) -> dict:
    """Summarize total spending, optionally grouped by category.

    Args:
        category: If provided, summarize only this category.
                  If omitted, returns a breakdown of all categories.

    Returns:
        A dict with totals per category and an overall grand total.
    """
    if not _expenses:
        return {"message": "No expenses recorded yet.", "total": 0.0}

    if category:
        if category not in VALID_CATEGORIES:
            return {
                "error": f"Invalid category '{category}'. "
                         f"Valid categories: {', '.join(VALID_CATEGORIES)}"
            }
        filtered = [e for e in _expenses if e["category"] == category]
        total = sum(e["amount"] for e in filtered)
        return {
            "category": category,
            "count": len(filtered),
            "total": round(total, 2),
        }

    # Full breakdown
    breakdown: dict[str, dict] = {}
    for expense in _expenses:
        cat = expense["category"]
        if cat not in breakdown:
            breakdown[cat] = {"count": 0, "total": 0.0}
        breakdown[cat]["count"] += 1
        breakdown[cat]["total"] = round(breakdown[cat]["total"] + expense["amount"], 2)

    grand_total = round(sum(e["amount"] for e in _expenses), 2)

    return {
        "breakdown": breakdown,
        "grand_total": grand_total,
        "expense_count": len(_expenses),
    }
