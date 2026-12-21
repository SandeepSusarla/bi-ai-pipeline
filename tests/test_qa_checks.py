"""The pass/fail rules of tests/qa/phase4_checks.py.

The SQL itself runs only against Snowflake, with `make qa`.
"""

from decimal import Decimal

import pytest

from tests.qa.phase4_checks import CHECKS, evaluate


def test_equal_passes_only_when_raw_and_mart_match():
    assert evaluate("equal", (Decimal("6428059.74"), Decimal("6428059.74"))) == "PASS"
    assert evaluate("equal", (53129, 53128)) == "FAIL"


def test_zero_passes_only_on_zero():
    assert evaluate("zero", (0,)) == "PASS"
    assert evaluate("zero", (2,)) == "FAIL"


def test_info_never_fails():
    assert evaluate("info", (13, 47106)) == "INFO"


def test_unknown_kind_is_an_error():
    with pytest.raises(ValueError):
        evaluate("approximately", (1, 1))


def test_every_check_has_a_known_kind_and_a_unique_name():
    assert {c.kind for c in CHECKS} <= {"equal", "zero", "info"}
    assert len({c.name for c in CHECKS}) == len(CHECKS)
