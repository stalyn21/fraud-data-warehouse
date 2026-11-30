from datetime import date, datetime
from decimal import Decimal

import pytest

from fraud_dw.validation import RowError, parse_row, tokenize_card
from tests.conftest import BASE, KEY


def test_parses_types_and_removes_prefix() -> None:
    row = parse_row(BASE, 2, KEY)
    assert row.occurred_at == datetime(2025, 1, 10, 12, 30)
    assert row.birth_date == date(1990, 1, 11)
    assert row.amount == Decimal("10.50")
    assert row.merchant == "Acme"
    assert row.card_last4 == "0001"
    assert row.is_fraud is False


def test_never_keeps_personal_data() -> None:
    text = repr(parse_row(BASE, 2, KEY))
    for value in (BASE["cc_num"], BASE["first"], BASE["last"], BASE["street"]):
        assert value not in text


def test_token_depends_on_key() -> None:
    assert tokenize_card("4000000000000001", KEY) == tokenize_card("4000000000000001", KEY)
    assert tokenize_card("4000000000000001", KEY) != tokenize_card("4000000000000001", b"x" * 32)


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("amt", "0"),
        ("amt", "-1"),
        ("amt", "NaN"),
        ("amt", "Infinity"),
        ("amt", "1.001"),
        ("amt", "1e30"),
        ("amt", "abc"),
        ("cc_num", "123"),
        ("cc_num", "4e15"),
        ("cc_num", "٤٠٠٠٠٠٠٠٠٠٠٠٠٠٠١"),
        ("trans_date_trans_time", "10/01/2025"),
        ("trans_date_trans_time", "2025-01-10T12:30:00Z"),
        ("dob", "2025-02-01"),
        ("dob", "x"),
        ("lat", "91"),
        ("merch_long", "-181"),
        ("is_fraud", "yes"),
        ("trans_num", ""),
        ("trans_num", "x" * 65),
        ("merchant", "a\x00b"),
        ("city", None),
    ],
)
def test_rejects_invalid_values_without_echoing_them(column: str, value: str | None) -> None:
    with pytest.raises(RowError) as error:
        parse_row({**BASE, column: value}, 2, KEY)
    assert str(error.value) == f"invalid {column}"


def test_rejects_extra_columns() -> None:
    with pytest.raises(RowError, match="too many columns"):
        parse_row({**BASE, None: ["extra"]}, 2, KEY)
