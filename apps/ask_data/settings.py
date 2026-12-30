"""Settings shared by the app, the evaluation, the daily digest and the MCP server."""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

MANIFEST = ROOT / "dbt" / "target" / "manifest.json"
METRICS = ROOT / "docs" / "metrics.md"
# Logs, feedback and cached answers. Gitignored: they contain questions and results.
STATE_DIR = Path(os.getenv("ASK_STATE_DIR", ROOT / "apps" / "ask_data" / ".state"))

# The cheapest current model for both agents. Move up only if the evaluation fails.
WRITER_MODEL = os.getenv("ASK_WRITER_MODEL", "claude-haiku-5-5")
REVIEWER_MODEL = os.getenv("ASK_REVIEWER_MODEL", "claude-haiku-5-5")

MAX_ROWS = 200  # LIMIT on every query
MIN_ORDERS = 10  # no group with fewer orders is ever returned
STATEMENT_TIMEOUT_S = 30
MAX_ROUNDS = 2  # how often the reviewer may send work back


def require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"{name} is not set. Add it to .env (see .env.example).")
    return value
