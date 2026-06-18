"""
ADK CLI shim.

adk.exe cannot be created on this machine (Windows trampoline issue).
This shim loads .env then delegates to google.adk.cli:main, accepting
all the same sub-commands and flags as the adk binary.

Usage (equivalent to the adk binary):
    python run_adk.py web [agents_dir]
    python run_adk.py run expense_agent
"""

import os
from pathlib import Path

# Load .env before the CLI starts so GOOGLE_API_KEY is in the environment.
_env = Path(__file__).parent / ".env"
if _env.exists():
    try:
        from dotenv import load_dotenv
        load_dotenv(_env, override=False)  # don't stomp vars already in shell
    except ImportError:
        pass  # dotenv not yet installed; rely on shell env

from google.adk.cli import main

if __name__ == "__main__":
    main()
