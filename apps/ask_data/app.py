"""Ask-the-data: a Streamlit page over pipeline.py. Start it with `make ask`."""

import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

# Streamlit starts this file as a script, so the repo root is not on the path yet.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from apps.ask_data.pipeline import AskData, Outcome  # noqa: E402
from apps.ask_data.report import (  # noqa: E402
    SERIES,
    Report,
    ReportBuilder,
    chart_columns,
    chart_png,
    is_report_request,
    label,
    to_markdown,
    to_pdf,
)
from apps.ask_data.settings import REVIEWER_MODEL, WRITER_MODEL  # noqa: E402
from apps.ask_data.store import AnswerCache, cache_key, save_feedback  # noqa: E402
from apps.ask_data.warehouse import Result  # noqa: E402

EXAMPLES = [
    "Which 5 product categories bring in the most revenue?",
    "Show the on-time delivery rate per month in 2017",
    "Executive summary of Q3 2017 delivery performance",
]


def answer(question: str) -> dict:
    app: AskData = st.session_state.app
    if is_report_request(question):
        report = ReportBuilder(app).build(question)
        return {"question": question, "report": report, "cost": report.cost_usd}
    history = [
        {"question": o.question, "sql": o.sql, "text": o.text}
        for turn in st.session_state.turns
        if (o := turn.get("outcome")) and o.status in ("answered", "clarify", "no_rows")
    ]
    cache = AnswerCache()
    key = cache_key(question, history, app.window)
    outcome = cache.get(key)
    if outcome is None:
        outcome = app.ask(question, history)
        cache.put(key, outcome)
    return {"question": question, "outcome": outcome, "key": key, "cost": outcome.cost_usd}


def failed(question: str, reason: str) -> dict:
    return {"question": question, "outcome": Outcome(question, "error", reason), "cost": 0.0}


def draw_chart(result: Result, kind: str) -> None:
    columns = chart_columns(result)
    if kind not in ("bar", "line") or columns is None:
        return
    x, y = (result.columns[i] for i in columns)
    frame = pd.DataFrame(result.rows, columns=result.columns)
    tooltip = [alt.Tooltip(c, title=label(c)) for c in result.columns]
    if kind == "line":
        frame[x] = frame[x].astype(str).str[:10]
        chart = alt.Chart(frame).mark_line(color=SERIES, strokeWidth=2, point={"size": 60})
        chart = chart.encode(
            x=alt.X(x, title=None, axis=alt.Axis(labelAngle=-35, grid=False)),
            y=alt.Y(y, title=label(y), scale=alt.Scale(zero=True)),
            tooltip=tooltip,
        )
    else:
        frame[x] = frame[x].astype(str)
        chart = alt.Chart(frame).mark_bar(color=SERIES, cornerRadiusEnd=4, height={"band": 0.7})
        chart = chart.encode(
            x=alt.X(y, title=label(y)),
            y=alt.Y(x, title=None, sort=None),
            tooltip=tooltip,
        )
    st.altair_chart(chart, width="stretch")


def show_outcome(turn: dict, number: int) -> None:
    outcome: Outcome = turn["outcome"]
    if outcome.status == "answered":
        st.markdown(outcome.text.replace("$", "\\$"))
    elif outcome.status == "error":
        st.error(outcome.text)
    else:
        st.info(outcome.text.replace("$", "\\$"))
    if outcome.result is not None:
        draw_chart(outcome.result, outcome.chart)
        frame = pd.DataFrame(outcome.result.rows, columns=map(label, outcome.result.columns))
        st.dataframe(frame, hide_index=True)
    if outcome.caveats:
        st.caption(" ".join(outcome.caveats))
    if outcome.sql:
        used = f"Tables: {', '.join(outcome.tables)}"
        if outcome.metrics:
            used += f". Definitions: {', '.join(outcome.metrics)} (docs/metrics.md)"
        st.caption(used)
        with st.expander("SQL that ran"):
            st.code(outcome.sql, language="sql")
    with st.expander("Checks"):
        for v in outcome.verdicts:
            st.write(f"{v['stage']}: **{v['verdict']}**. {' '.join(v['reasons'])}")
        st.write("From the cache: $0" if outcome.from_cache else f"Cost: ${outcome.cost_usd:.4f}")
    if outcome.status != "error":
        ask_feedback(turn, number)


def ask_feedback(turn: dict, number: int) -> None:
    vote = st.feedback("thumbs", key=f"vote_{number}")
    if vote is None or turn.get("voted"):
        if turn.get("voted"):
            st.caption("Thanks, saved.")
        return
    if vote == 1:
        save_feedback(turn["outcome"], good=True)
        turn["voted"] = True
        st.rerun()
    with st.form(f"note_{number}"):
        note = st.text_input("What is wrong?")
        if st.form_submit_button("Save"):
            save_feedback(turn["outcome"], good=False, note=note)
            AnswerCache().forget(turn["key"])  # so asking again gives a new answer
            turn["voted"] = True
            st.rerun()


def show_report(report: Report, number: int) -> None:
    if report.status != "ready":
        (st.error if report.status == "error" else st.info)(report.text.replace("$", "\\$"))
        return
    st.subheader(report.title)
    for column, headline in zip(
        st.columns(len(report.headlines) or 1), report.headlines, strict=False
    ):
        column.metric(headline.label, headline.value)
    for paragraph in report.commentary:
        st.markdown(paragraph.replace("$", "\\$"))
    for part in report.parts[1:]:
        st.markdown(f"**{part.heading}**")
        if png := chart_png(part):
            st.image(png)
    st.caption(" ".join(report.caveats))
    left, right = st.columns(2)
    left.download_button("Download PDF", to_pdf(report), "report.pdf", key=f"pdf_{number}")
    right.download_button("Download Markdown", to_markdown(report), "report.md", key=f"md_{number}")
    with st.expander("SQL that ran"):
        for part in report.parts:
            st.code(part.sql, language="sql")


def sidebar() -> str | None:
    with st.sidebar:
        st.metric(
            "Claude cost this session", f"${sum(t['cost'] for t in st.session_state.turns):.4f}"
        )
        st.caption(f"Writer: {WRITER_MODEL}. Reviewer: {REVIEWER_MODEL}.")
        if st.button("New conversation"):
            st.session_state.clear()
            st.rerun()
        st.write("Examples")
        clicked = [text for text in EXAMPLES if st.button(text)]
    return clicked[0] if clicked else None


def make_app() -> AskData:
    return AskData()


def main() -> None:
    st.set_page_config(page_title="Ask the data", page_icon=":bar_chart:")
    st.title("Ask the data")
    st.caption(
        "Questions about Olist orders, deliveries, reviews and payments. Every number comes from a "
        "query on the marts, checked by a second agent."
    )
    if "app" not in st.session_state:
        st.session_state.app, st.session_state.turns = make_app(), []
    clicked = sidebar()
    for number, turn in enumerate(st.session_state.turns):
        with st.chat_message("user"):
            st.write(turn["question"])
        with st.chat_message("assistant"):
            if "report" in turn:
                show_report(turn["report"], number)
            else:
                show_outcome(turn, number)
    question = st.chat_input("Ask a question, or a follow-up") or clicked
    if question:
        with st.chat_message("user"):
            st.write(question)
        with st.spinner("Writing, checking and running the query..."):
            try:
                turn = answer(question)
            except RuntimeError as error:  # a missing setting, with its name
                turn = failed(question, str(error))
            except Exception as error:  # for example no connection to Snowflake
                turn = failed(question, f"Something went wrong ({type(error).__name__}).")
        st.session_state.turns.append(turn)
        st.rerun()


main()
