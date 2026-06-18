"""
ambient-expense-agent app package.

The ADK runner discovers root_agent from this package.
The App name must match the directory name ('app').
"""

from .agent import root_agent

__all__ = ["root_agent"]
