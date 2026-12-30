# 0009: The AI layer: agents propose, code decides

- **Status:** accepted
- **Date:** 2026-12-30

## Context
People want answers without writing SQL, and explanations when a run fails. A language model can write SQL and text, but it can
also invent a number, show a person's data, or follow an instruction hidden in the data. A prompt asks it not to. It can't
guarantee it.

## Decision
- **Python controls the path; the agents only fill in steps.** Plan, guard, SQL review, run, draft, number check, answer review.
  The code is one readable loop (`apps/ask_data/pipeline.py`), without an agent framework.
- **Three locks on the SQL,** each enough on its own to protect RAW and SHARE:
  1. The Snowflake user has the role REPORTER only, which can't read them or write anything.
  2. `guard.py` parses the SQL with sqlglot: one SELECT, seven marts, listed functions only, always a LIMIT.
  3. The reviewer agent compares the SQL with the question. It is the only one that understands meaning.
- **The minimum of 10 orders is written into the SQL.** The guard adds `HAVING COUNT(DISTINCT ORDER_ID) >= 10` to every group, so
  Snowflake leaves small groups out before any agent sees them. For steps with one row per person or seller, it carries the order
  count along and applies the rule one step later. Otherwise the repeat-customer rate would ignore most customers.
- **IDs can be counted and joined, never shown.** The guard follows renamed columns through CTEs. Seller and product IDs count too,
  so "top sellers" shows rank, city and state, unlike the Power BI page.
- **Every number in a text is compared with the query results by code.** A rounding, a percentage, a column total and a row count
  are allowed. A second model could miss a wrong digit; a comparison can't. The caveats are fixed sentences that code picks.
- **The cheapest model first:** `claude-haiku-5-5` for every role. The evaluation decides whether that is enough: at least 22 of 25
  right, and no wrong number or private value shown.
- **Expected answers are SQL, not numbers.** They run together with the app's query, because every shop day changes the data.
- **Triage and digest get text and return text.** They have no tools. Python calculates the digest's numbers and flags;
  Claude words them. Triage gets the log only after two rounds of secret removal, and a failure in it never hides the real one.
- **The MCP server reuses the same guard, reviewer and user,** so there is one set of rules, not two.

## Alternatives considered
- **Snowflake Cortex Analyst:** less code, but the checks wouldn't be ours to build and explain. It also needs its own semantic model.
- **An agent that calls a SQL tool in a loop:** more flexible for hard questions, but cost and path vary per question, and it is
  harder to prove that every answer was reviewed.
- **Guardrails in the prompt only:** nothing to test in CI, and one clever question can defeat it.
- **dbt's semantic layer for the metrics:** the right next step for more metrics. For 16, `docs/metrics.md` is enough.
- **One agent that checks itself:** cheaper, but it tends to repeat its own mistake.

## Consequences
- An answer takes at least four Claude calls. The answer cache makes a repeated question free until the marts are rebuilt.
- **The guard is strict.** Some valid SQL is refused, such as UNION or a window function on single orders. The agent gets the reason
  and has two more tries.
- **What the minimum can't stop:** two allowed totals can be subtracted ("all states" minus "all but Acre"). Stopping that needs
  noise or a query history per person. The users here may see the marts in Power BI, so we accept it.
- **A clarifying question or a refusal is checked by code only,** not by the reviewer. No query ran, so any new number is rejected.
- **With `query_marts`, the MCP client writes the final text,** and our reviewer never sees it. `ask_marts` has the full check.
- Question and result go to the Anthropic API. The marts have no names or contact details, and results have no IDs.
- A new mart must be added to the guard's list by hand. That is on purpose.
