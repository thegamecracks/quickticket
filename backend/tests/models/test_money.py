"""Tests for the Money value type."""

import pytest

from quickticket.models import Currency, Money


@pytest.mark.parametrize(
    ("amount", "currency", "expected"),
    [
        # Most currencies have two decimal places, so the amount is cents.
        (0, Currency.CAD, "$0.00"),
        (2500, Currency.CAD, "$25.00"),
        (1234, Currency.USD, "US$12.34"),
        (1234567, Currency.EUR, "€12,345.67"),
        # Some currencies have none, so the amount is already whole units.
        (1500, Currency.JPY, "JP¥1,500"),
        (5, Currency.ISK, "ISK5"),
    ],
)
def test_str_formats_the_amount_in_its_currency(
    amount: int,
    currency: Currency,
    expected: str,
) -> None:
    assert str(Money(amount=amount, currency=currency)) == expected
