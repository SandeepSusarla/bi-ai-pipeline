"""What the app remembers on disk: cached answers and the user's feedback."""

import dataclasses
import hashlib
import json

import yaml

from apps.ask_data import llm
from apps.ask_data.agents import RULES, WRITER
from apps.ask_data.pipeline import Outcome
from apps.ask_data.settings import REVIEWER_MODEL, WRITER_MODEL
from apps.ask_data.warehouse import Result

CACHED_STATUSES = {"answered", "declined"}


def cache_key(question: str, history: list[dict], window: Result) -> str:
    """The same question gets a new key after a new load, a new prompt or model, or in a follow-up.

    window contains the time the marts were built, so an answer never outlives its data.
    """
    parts = {
        "question": " ".join(question.lower().split()).rstrip("?!. "),
        "history": [[turn["question"], turn.get("sql")] for turn in history[-3:]],
        "data": window.rows,
        "agents": [WRITER_MODEL, REVIEWER_MODEL, RULES, WRITER],
    }
    return hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()


class AnswerCache:
    """Answers in .state/cache/, one file per key."""

    def __init__(self):
        self.folder = llm.STATE_DIR / "cache"

    def _path(self, key: str):
        return self.folder / f"{key}.json"

    def get(self, key: str) -> Outcome | None:
        if not self._path(key).is_file():
            return None
        saved = json.loads(self._path(key).read_text())
        result = Result(**saved["result"]) if saved["result"] else None
        return Outcome(**{**saved, "result": result, "cost_usd": 0.0, "from_cache": True})

    def put(self, key: str, outcome: Outcome) -> None:
        if outcome.status in CACHED_STATUSES:
            self.folder.mkdir(parents=True, exist_ok=True)
            self._path(key).write_text(json.dumps(dataclasses.asdict(outcome), default=str))

    def forget(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


def save_feedback(outcome: Outcome, good: bool, note: str = "") -> None:
    """Every vote goes to feedback.jsonl. A bad answer also becomes a draft evaluation question."""
    vote = {
        "good": good,
        "question": outcome.question,
        "sql": outcome.sql,
        "answer": outcome.text,
        "note": note,
    }
    llm.log("feedback", vote)
    if good:
        return
    case = {
        "id": "new",
        "question": outcome.question,
        "expect": "answer",
        "compare": "value",
        "sql": "TODO: write the right SQL, then move this to apps/ask_data/eval/questions.yml",
        "app_sql": outcome.sql,
        "note": note,
    }
    with open(llm.STATE_DIR / "failed_questions.yml", "a") as file:
        file.write(yaml.safe_dump([case], sort_keys=False, allow_unicode=True) + "\n")
