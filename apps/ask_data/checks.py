"""Code checks on a drafted answer: every number must come from the results, and nothing private.

The reviewer agent reads for meaning. These checks don't read, they compare, so they can't be
talked into anything.
"""

import re

from apps.ask_data.warehouse import Result

NUMBER = re.compile(
    r"(?<![\w.])[-\u2212]?\$?\d[\d,]*(?:\.\d+)?(?:\s?(?:million|thousand|[kKmM])\b|\s?%)?"
)
DATE = re.compile(r"\b\d{4}-\d{2}(?:-\d{2})?\b")
SCALES = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6}
# Olist IDs are 32 hex characters; our surrogate keys are 32 or 64.
KEY = re.compile(r"\b[0-9a-fA-F]{32,64}\b")
OTHER_ZONES = re.compile(r"\b(?:RAW|SHARE)\.[A-Za-z_]+", re.IGNORECASE)
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.\w+\b")


def number_problems(text: str, results: list[Result], question: str = "") -> list[str]:
    """Numbers in the text that are not in the results, nor a rounding, %, total or row count."""
    known = _known_numbers(results)
    asked = {_value(n)[0] for n in _numbers(question)}
    cells = {str(cell) for result in results for row in result.rows for cell in row}
    dates = {cell[: len(d)] for cell in cells for d in DATE.findall(cell)} | {
        c[:n] for c in cells if DATE.match(c) for n in (4, 7, 10)
    }
    problems = []
    for date in DATE.findall(text):
        if date not in dates and date not in question:
            problems.append(f"The date {date} is not in the results.")
    for shown in _numbers(DATE.sub(" ", text)):
        value, tolerance = _value(shown)
        if value in asked or shown in dates or _is_day_of(shown, dates):
            continue
        if not any(abs(value - number) <= tolerance for number in known):
            problems.append(f"The number {shown.strip()} is not in the results.")
    return problems


def private_problems(text: str) -> list[str]:
    problems = []
    if KEY.search(text):
        problems.append("It contains an ID or a hashed key.")
    if OTHER_ZONES.search(text):
        problems.append("It names something in RAW or SHARE.")
    if EMAIL.search(text):
        problems.append("It contains an email address.")
    return problems


def result_problems(result: Result) -> list[str]:
    """The same check on the table itself, before anyone (Claude included) sees it."""
    return private_problems("\n".join(str(cell) for row in result.rows for cell in row))


def _numbers(text: str) -> list[str]:
    return [match.group() for match in NUMBER.finditer(text)]


def _value(shown: str) -> tuple[float, float]:
    """The value, and how far off a correct rounding can be: 12.3 stands for 12.25 to 12.35."""
    text = shown.replace("\u2212", "-").replace("$", "").replace(",", "").lower().strip()
    digits = re.match(r"-?\d+(?:\.\d+)?", text).group()
    unit = text[len(digits) :].strip()
    decimals = len(digits.partition(".")[2])
    scale = SCALES.get(unit, 0.01 if unit == "%" else 1.0)
    return float(digits) * scale, 0.5 * 10**-decimals * scale * 1.0001


def _known_numbers(results: list[Result]) -> set[float]:
    known: set[float] = set()
    for result in results:
        known.add(float(len(result.rows)))
        for name, column in zip(result.columns, zip(*result.rows, strict=True), strict=False):
            numbers = [float(v) for v in column if isinstance(v, (int, float))]
            if "PERCENT" in name.upper():  # 40.0 in the table, "40%" (0.4) in the text
                numbers += [n / 100 for n in numbers]
                known.update(numbers)
                continue
            known.update(numbers)
            if len(numbers) > 1:
                known.add(sum(numbers))
        known.update(float(n) for n in range(1, min(len(result.rows), 10) + 1))  # ranks
    # "Fell by 3.2" is right for -3.2, and a rate of 0.921 may be written as 92.1 without the %.
    rates = {n * 100 for n in known if abs(n) < 1}
    return known | rates | {abs(n) for n in known | rates}


def _is_day_of(shown: str, dates: set[str]) -> bool:
    """The 18 in "18 January 2018", when 2018-01-18 is in the results."""
    text = shown.strip()
    return text.isdigit() and (
        text in {d[:4] for d in dates} or text.zfill(2) in {d[8:10] for d in dates if len(d) == 10}
    )
