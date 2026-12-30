"""One-page executive report, only when the user asks for one.

Code recognises the request, so a model can never decide to write a report by itself. Each part goes
through the same guard, reviewer and number check as a normal answer.
"""

import base64
import io
import re
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from apps.ask_data import checks
from apps.ask_data.agents import _context, _feedback, as_data
from apps.ask_data.llm import LLMError, log
from apps.ask_data.pipeline import AskData, _is_sql_error, caveats
from apps.ask_data.settings import MAX_ROUNDS
from apps.ask_data.warehouse import Result

REQUEST = re.compile(
    r"\b(executive|management|one[- ]page|board)\s+(summary|report|briefing|overview)\b", re.I
)
MAX_PARTS = 3


def is_report_request(question: str) -> bool:
    return bool(REQUEST.search(question))


class ReportPart(BaseModel):
    heading: str
    question: str = Field(description="The one question that this part answers")
    sql: str
    chart: str = Field(description="none, bar or line")


class ReportPlan(BaseModel):
    title: str
    clarify: str = Field(description="One question if the request is ambiguous, else empty")
    parts: list[ReportPart]


class Headline(BaseModel):
    label: str
    value: str = Field(description="One number from the results, rounded and with its unit")


class ReportDraft(BaseModel):
    headlines: list[Headline]
    commentary: list[str] = Field(description="Two to four short paragraphs")


@dataclass
class Part:
    heading: str
    sql: str
    chart: str
    result: Result


@dataclass
class Report:
    status: str  # ready, clarify, blocked or error
    text: str = ""
    title: str = ""
    headlines: list[Headline] = field(default_factory=list)
    commentary: list[str] = field(default_factory=list)
    parts: list[Part] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)
    data_through: str = ""
    cost_usd: float = 0.0


PLAN_TASK = f"""Write a REPORT PLAN for a one-page executive report: a title and 2 to {MAX_PARTS} \
parts. The first part is one row with the headline numbers, chart "none". The others are a trend \
("line") or a ranking ("bar") with at most 12 rows, two columns: a label, then one number. The \
SQL rules for a PLAN apply to each part. If the period or topic is unclear, set clarify instead."""

DRAFT_TASK = """Write the REPORT DRAFT: three or four headline numbers and two or three short \
paragraphs of commentary. The rules for a DRAFT apply: only facts from these results, no causes \
and no advice."""


class ReportBuilder:
    def __init__(self, app: AskData):
        self.app = app

    def build(self, request: str) -> Report:
        spent = self.app.claude.usage.cost_usd
        try:
            report = self._build(request)
        except LLMError as error:
            report = Report("error", str(error))
        report.cost_usd = self.app.claude.usage.cost_usd - spent
        log("reports", {"request": request, "status": report.status, "cost_usd": report.cost_usd})
        return report

    def _ask(self, purpose: str, message: str, output):
        writer = self.app.writer
        return self.app.claude.ask(purpose, writer.model, writer.system, message, output)

    def _build(self, request: str) -> Report:
        base = _context(request, [], self.app.window)
        reasons, previous = [], ""
        for _ in range(MAX_ROUNDS + 1):
            message = f"{base}\n\n{PLAN_TASK}"
            if reasons:
                message += _feedback(previous, reasons)
            plan = self._ask("report_plan", message, ReportPlan)
            if plan.clarify:
                return Report("clarify", self._safe_question(plan.clarify, request))
            previous = plan.model_dump_json()
            parts, notes, reasons = self._run(plan)
            if not reasons:
                break
        else:
            return Report("blocked", "I can't build this report: " + " ".join(reasons))
        return self._write(request, base, plan.title, parts, notes)

    def _safe_question(self, text: str, request: str) -> str:
        if checks.private_problems(text) or checks.number_problems(
            text, [self.app.window], request
        ):
            return "Which period and topic should the report cover?"
        return text

    def _run(self, plan: ReportPlan) -> tuple[list[Part], list[str], list[str]]:
        parts, notes = [], []
        for part in plan.parts[:MAX_PARTS]:
            query, verdict, reasons = self.app._judge_sql(part.question, [], part.sql)
            log("verdicts", {"question": part.question, "stage": "report_sql", "verdict": verdict})
            if verdict != "approve":
                return [], [], [f"{part.heading}: {reason}" for reason in reasons or ["refused"]]
            try:
                result = self.app.warehouse.run(query)
            except Exception as error:
                if not _is_sql_error(error):
                    raise
                return [], [], [f"{part.heading}: {str(error).splitlines()[-1][:300]}"]
            if not result.rows or checks.result_problems(result):
                return [], [], [f"{part.heading}: no result that can be shown."]
            parts.append(Part(part.heading, query.sql, part.chart, result))
            notes += [note for note in caveats(query, result) if note not in notes]
        return parts, notes, [] if parts else ["The plan has no parts."]

    def _write(self, request, base, title, parts, notes) -> Report:
        everything = "\n\n".join(f"{p.heading}\n{p.sql}\n{as_data(p.result)}" for p in parts)
        results = [part.result for part in parts] + [self.app.window]
        reasons, previous = [], ""
        for _ in range(MAX_ROUNDS + 1):
            message = f"{base}\n\n{everything}\n\n{DRAFT_TASK}"
            if reasons:
                message += _feedback(previous, reasons)
            draft = self._ask("report_draft", message, ReportDraft)
            previous = "\n".join(
                [title, *(f"{h.label}: {h.value}" for h in draft.headlines), *draft.commentary]
            )
            reasons = checks.private_problems(previous)
            reasons += checks.number_problems(previous, results, request)
            verdict = "revise"
            if not reasons:
                combined = Result(
                    ["PART", "COLUMNS", "ROWS"],
                    [[p.heading, p.result.columns, p.result.rows] for p in parts],
                )
                sql = "\n\n".join(part.sql for part in parts)
                review = self.app.reviewer.review_answer(
                    request, [], self.app.window, sql, combined, previous
                )
                verdict, reasons = review.verdict, review.reasons
            log("verdicts", {"question": request, "stage": "report", "verdict": verdict})
            if verdict == "approve":
                return Report(
                    status="ready",
                    title=title,
                    headlines=draft.headlines,
                    commentary=draft.commentary,
                    parts=parts,
                    caveats=notes,
                    data_through=str(self.app.window.rows[0][1]),
                )
            if verdict == "block":
                break
        return Report("blocked", "I can't show this report: it did not pass the final check.")


# --- Files to download ---

INK, MUTED, GRID, SERIES = "#0b0b0b", "#52514e", "#e1e0d9", "#257de0"


def chart_columns(result: Result) -> tuple[int, int] | None:
    """(label column, number column) if the table can be a chart: 2 or more rows, both kinds."""
    if len(result.rows) < 2:
        return None

    def is_number(index: int) -> bool:
        cells = [row[index] for row in result.rows]
        return all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in cells)

    numbers = [i for i in range(len(result.columns)) if is_number(i)]
    labels = [i for i in range(len(result.columns)) if i not in numbers]
    # A rank or a year is a number too, but it makes a better label than a value.
    if not labels and len(numbers) > 1:
        labels = [numbers.pop(0)]
    return (labels[0], numbers[-1]) if labels and numbers else None


def is_rate(column: str) -> bool:
    return bool(re.search(r"RATE|SHARE", column.upper())) and "BRL" not in column.upper()


def show(value, column: str = "") -> str:
    if isinstance(value, bool) or value is None:
        return {True: "yes", False: "no", None: ""}[value]
    if is_rate(column) and isinstance(value, (int, float)) and abs(value) <= 1:
        return f"{value:.1%}"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        return f"{value:,.2f}" if abs(value) < 10 else f"{value:,.{int(abs(value) < 1000)}f}"
    return str(value)


def label(name: str) -> str:
    return name.replace("_", " ").capitalize().replace(" usd", " USD").replace(" brl", " BRL")


def _short(value) -> str:
    text = str(value)
    return text[:7] if re.fullmatch(r"\d{4}-\d{2}-01(T00:00:00)?", text) else text[:28]


def _tick(value: float, column: str) -> str:
    return f"{value:.0%}" if is_rate(column) else f"{value:,.0f}"


def chart_png(part: Part) -> bytes | None:
    columns = chart_columns(part.result)
    if part.chart not in ("bar", "line") or columns is None:
        return None
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    names = [_short(row[columns[0]]) for row in part.result.rows[:24]]
    values = [row[columns[1]] for row in part.result.rows[:24]]
    column = part.result.columns[columns[1]]
    figure, axis = plt.subplots(figsize=(7, 2.3), dpi=170)
    if part.chart == "line":
        axis.plot(names, values, color=SERIES, linewidth=2, marker="o", markersize=5)
        axis.grid(axis="y", color=GRID, linewidth=0.8)
        axis.set_ylim(bottom=0, top=max(values) * 1.18)
        axis.annotate(
            show(values[-1], column),
            (len(values) - 1, values[-1]),
            xytext=(0, 7),
            textcoords="offset points",
            ha="center",
            fontsize=8,
            color=INK,
        )
        axis.yaxis.set_major_formatter(lambda value, _: _tick(value, column))
        if len(names) > 8:
            axis.tick_params(axis="x", rotation=35)
    else:
        bars = axis.barh(names, values, color=SERIES, height=0.62)
        axis.bar_label(bars, [show(v, column) for v in values], padding=4, fontsize=8, color=INK)
        axis.invert_yaxis()
        axis.margins(x=0.14)
        axis.xaxis.set_visible(False)
    axis.spines[["top", "right", "left", "bottom"]].set_visible(False)
    axis.tick_params(length=0, labelsize=8, colors=MUTED)
    axis.set_title(label(column), loc="left", fontsize=8.5, color=MUTED, pad=8)
    buffer = io.BytesIO()
    figure.savefig(buffer, format="png", bbox_inches="tight", facecolor="white")
    plt.close(figure)
    return buffer.getvalue()


def to_markdown(report: Report) -> str:
    lines = [f"# {report.title}", "", f"Data through {report.data_through} (purchase dates).", ""]
    lines += [f"- **{h.label}:** {h.value}" for h in report.headlines] + [""]
    for paragraph in report.commentary:
        lines += [paragraph, ""]
    for part in report.parts[1:]:
        lines += [f"## {part.heading}", ""]
        if png := chart_png(part):
            data = base64.b64encode(png).decode()
            lines += [f"![{part.heading}](data:image/png;base64,{data})", ""]
        lines.append("| " + " | ".join(label(c) for c in part.result.columns) + " |")
        lines.append("|" + "---|" * len(part.result.columns))
        for row in part.result.rows:
            cells = [show(v, c) for v, c in zip(row, part.result.columns, strict=True)]
            lines.append("| " + " | ".join(cell.replace("|", "/") for cell in cells) + " |")
        lines.append("")
    lines += ["## Notes", "", *[f"- {note}" for note in report.caveats], ""]
    lines += ["Every number comes from a query on ANALYTICS.MARTS that ran for this report."]
    return "\n".join(lines) + "\n"


def to_pdf(report: Report) -> bytes:
    from fpdf import FPDF
    from matplotlib import get_data_path

    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(False)  # one page
    fonts = f"{get_data_path()}/fonts/ttf"
    pdf.add_font("Sans", "", f"{fonts}/DejaVuSans.ttf")
    pdf.add_font("Sans", "B", f"{fonts}/DejaVuSans-Bold.ttf")
    pdf.add_page()
    pdf.set_margins(15, 14)
    pdf.set_xy(15, 14)
    pdf.set_font("Sans", "B", 16)
    pdf.multi_cell(180, 8, report.title, align="L", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Sans", "", 8)
    pdf.set_text_color(MUTED)
    pdf.cell(180, 6, f"Data through {report.data_through} (purchase dates)")
    pdf.ln(9)

    headlines = report.headlines[:4]
    width, top = 180 / max(len(headlines), 1), pdf.get_y()
    for number, headline in enumerate(headlines):
        pdf.set_xy(15 + number * width, top)
        pdf.set_text_color(INK)
        pdf.set_font("Sans", "B", 15)
        pdf.cell(width - 3, 8, headline.value[:16])
        pdf.set_xy(15 + number * width, top + 8)
        pdf.set_text_color(MUTED)
        pdf.set_font("Sans", "", 7.5)
        pdf.multi_cell(width - 3, 3.8, headline.label, align="L")
    pdf.set_xy(15, top + 20)

    pdf.set_text_color(INK)
    pdf.set_font("Sans", "", 9)
    for paragraph in report.commentary:
        pdf.multi_cell(180, 4.8, paragraph, align="L", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)

    pictures = [(p.heading, png) for p in report.parts[1:] if (png := chart_png(p))][:2]
    room = 268 - pdf.get_y() - 12 * len(pictures)
    for heading, png in pictures:
        pdf.set_font("Sans", "B", 10)
        pdf.cell(180, 6, heading, new_x="LMARGIN", new_y="NEXT")
        height = min(62, room / len(pictures))
        pdf.image(png, x=15, w=180, h=height, keep_aspect_ratio=True)
        pdf.ln(4)

    pdf.set_xy(15, 272)
    pdf.set_font("Sans", "", 6.5)
    pdf.set_text_color(MUTED)
    notes = " ".join(report.caveats)
    pdf.multi_cell(180, 3.2, f"{notes} Every number comes from a query that ran for this report.")
    return bytes(pdf.output())
