"""
Basic smoke tests for expense tools.
Run with: uv run pytest
"""

import pytest
from app.tools import record_expense, list_expenses, summarize_expenses


def test_record_expense_success():
    result = record_expense(amount=12.50, category="Food", description="Coffee and bagel")
    assert result["success"] is True
    assert result["expense"]["amount"] == 12.50
    assert result["expense"]["category"] == "Food"


def test_record_expense_invalid_category():
    result = record_expense(amount=10.0, category="InvalidCat", description="Test")
    assert "error" in result


def test_record_expense_invalid_amount():
    result = record_expense(amount=-5.0, category="Food", description="Negative")
    assert "error" in result


def test_list_expenses():
    result = list_expenses()
    assert "expenses" in result
    assert isinstance(result["expenses"], list)


def test_summarize_expenses():
    result = summarize_expenses()
    assert "grand_total" in result or "message" in result
