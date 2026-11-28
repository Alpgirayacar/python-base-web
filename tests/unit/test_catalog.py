"""Spec 0003: prices typed in the product editor."""

from decimal import Decimal

import pytest

from app.core.errors import RuleViolationError
from app.service.catalog import parse_price


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("", None),
        ("   ", None),
        ("1250", Decimal("1250.00")),
        ("1250.5", Decimal("1250.50")),
        ("1250,50", Decimal("1250.50")),
        ("1.250,50", Decimal("1250.50")),
        ("1,250.50", Decimal("1250.50")),
        ("1 250,50", Decimal("1250.50")),
        ("0", Decimal("0.00")),
    ],
)
def test_parse_price_reads_the_usual_ways_of_typing_a_price(
    typed: str, expected: Decimal | None
) -> None:
    assert parse_price(typed) == expected


@pytest.mark.parametrize(
    "typed", ["abc", "-5", "1.234", "12,345", "NaN", "Infinity", "1e3x", "10000000000"]
)
def test_parse_price_refuses_what_is_not_a_price(typed: str) -> None:
    with pytest.raises(RuleViolationError) as caught:
        parse_price(typed)
    assert caught.value.code == "price_invalid"
