"""A small wrapper around the Claude API: structured answers, cost per call, a spending cap."""

import datetime as dt
import json
from dataclasses import dataclass, field

import anthropic
from pydantic import BaseModel, ValidationError

from apps.ask_data.settings import STATE_DIR

# US dollars per million tokens: input, output, cache write (5 minutes), cache read.
# Checked on 2026-12-30: https://platform.claude.com/docs/en/about-claude/pricing
# Haiku 5.5 costs 5 times more for prompts over 100,000 tokens. Ours are about 10,000.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01),
    "claude-sonnet-5-6": (2.00, 10.00, 2.50, 0.10),
    "claude-opus-5-6": (4.00, 20.00, 5.00, 0.20),
}
MAX_TOKENS = 8000


class LLMError(Exception):
    """Claude gave no usable answer. The message is written for the user."""


class BudgetExceeded(LLMError):
    pass


@dataclass
class Usage:
    """Adds up what was spent, and stops new calls at the limit."""

    limit_usd: float | None = None
    cost_usd: float = 0.0
    calls: list[dict] = field(default_factory=list)

    def check(self) -> None:
        if self.limit_usd is not None and self.cost_usd >= self.limit_usd:
            raise BudgetExceeded(f"The spending limit of ${self.limit_usd:.2f} is reached.")

    def add(self, call: dict) -> None:
        self.calls.append(call)
        self.cost_usd += call["cost_usd"]


def cost_usd(model: str, usage) -> float:
    in_price, out_price, write_price, read_price = PRICES[model]
    return (
        usage.input_tokens * in_price
        + usage.output_tokens * out_price
        + (usage.cache_creation_input_tokens or 0) * write_price
        + (usage.cache_read_input_tokens or 0) * read_price
    ) / 1_000_000


def log(kind: str, record: dict) -> None:
    """Append one JSON line to .state/<kind>.jsonl."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    line = {"at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"), **record}
    with open(STATE_DIR / f"{kind}.jsonl", "a") as file:
        file.write(json.dumps(line, default=str) + "\n")


class Claude:
    """ask() sends one request and returns an object of the wanted type."""

    def __init__(self, usage: Usage | None = None, client=None):
        self.usage = usage or Usage()
        self._client = client

    @property
    def client(self):
        if self._client is None:
            self._client = anthropic.Anthropic(timeout=90.0)
        return self._client

    def ask[T: BaseModel](
        self, purpose: str, model: str, system: list[str], message: str, output: type[T]
    ) -> T:
        """system = parts from most to least stable. The cache covers all of them."""
        self.usage.check()
        blocks = [{"type": "text", "text": text} for text in system]
        blocks[-1]["cache_control"] = {"type": "ephemeral"}
        try:
            response = self.client.messages.parse(
                model=model,
                max_tokens=MAX_TOKENS,
                system=blocks,
                messages=[{"role": "user", "content": message}],
                output_config={"effort": "medium"},
                output_format=output,
            )
        except (ValidationError, json.JSONDecodeError) as error:
            raise LLMError("Claude's answer was cut off or malformed. Please try again.") from error
        except anthropic.AuthenticationError as error:
            raise LLMError("The Anthropic API key is missing or wrong (see .env).") from error
        except anthropic.APIStatusError as error:
            raise LLMError(f"The Claude API returned an error: {error.message}") from error
        except anthropic.APIConnectionError as error:
            raise LLMError("The Claude API can't be reached.") from error
        call = {
            "purpose": purpose,
            "model": model,
            "input_tokens": response.usage.input_tokens,
            "output_tokens": response.usage.output_tokens,
            "cache_write_tokens": response.usage.cache_creation_input_tokens or 0,
            "cache_read_tokens": response.usage.cache_read_input_tokens or 0,
            "cost_usd": cost_usd(model, response.usage),
        }
        self.usage.add(call)
        log("calls", call)
        if response.stop_reason != "end_turn" or response.parsed_output is None:
            raise LLMError(f"Claude gave no usable answer ({response.stop_reason}).")
        return response.parsed_output
