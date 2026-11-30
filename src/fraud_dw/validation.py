import hashlib
import hmac
import re
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, NamedTuple

REQUIRED_COLUMNS = frozenset(
    [
        "trans_date_trans_time",
        "cc_num",
        "merchant",
        "category",
        "amt",
        "gender",
        "city",
        "state",
        "zip",
        "lat",
        "long",
        "job",
        "dob",
        "trans_num",
        "merch_lat",
        "merch_long",
        "is_fraud",
    ]
)
MAX_AMOUNT = Decimal("99999999.99")
CARD = re.compile(r"[0-9]{11,19}")


class Row(NamedTuple):
    line_number: int
    trans_num: str
    occurred_at: datetime
    card_token: str
    card_last4: str
    merchant: str
    category: str
    amount: Decimal
    gender: str
    birth_date: date
    job: str
    city: str
    state: str
    zip: str
    lat: Decimal
    long: Decimal
    merchant_lat: Decimal
    merchant_long: Decimal
    is_fraud: bool


class RowError(ValueError):
    """Messages name the column but never include its value."""


def tokenize_card(number: str, key: bytes) -> str:
    """Keyed hash: card numbers are too predictable for a plain one."""
    return hmac.new(key, number.encode(), hashlib.sha256).hexdigest()


def parse_row(raw: Mapping[Any, Any], line_number: int, key: bytes) -> Row:
    if None in raw:
        raise RowError("too many columns")

    def text(name: str, limit: int = 200) -> str:
        value = raw.get(name)
        cleaned = value.strip() if isinstance(value, str) else ""
        if not cleaned or len(cleaned) > limit or "\x00" in cleaned:
            raise RowError(f"invalid {name}")
        return cleaned

    def number(name: str) -> Decimal:
        try:
            value = Decimal(text(name, 40))
        except InvalidOperation:
            raise RowError(f"invalid {name}") from None
        if not value.is_finite():
            raise RowError(f"invalid {name}")
        return value

    def coordinate(name: str, limit: int) -> Decimal:
        value = number(name)
        if abs(value) > limit:
            raise RowError(f"invalid {name}")
        return value.quantize(Decimal("0.000001"))

    try:
        occurred_at = datetime.fromisoformat(text("trans_date_trans_time"))
    except ValueError:
        raise RowError("invalid trans_date_trans_time") from None
    if occurred_at.tzinfo is not None:
        raise RowError("invalid trans_date_trans_time")
    try:
        birth_date = date.fromisoformat(text("dob"))
    except ValueError:
        raise RowError("invalid dob") from None
    if birth_date > occurred_at.date():
        raise RowError("invalid dob")

    card = text("cc_num")
    if not CARD.fullmatch(card):
        raise RowError("invalid cc_num")

    amount = number("amt")
    if not 0 < amount <= MAX_AMOUNT or amount != amount.quantize(Decimal("0.01")):
        raise RowError("invalid amt")

    is_fraud = text("is_fraud")
    if is_fraud not in ("0", "1"):
        raise RowError("invalid is_fraud")

    return Row(
        line_number=line_number,
        trans_num=text("trans_num", 64),
        occurred_at=occurred_at,
        card_token=tokenize_card(card, key),
        card_last4=card[-4:],
        merchant=text("merchant").removeprefix("fraud_"),
        category=text("category"),
        amount=amount,
        gender=text("gender", 10),
        birth_date=birth_date,
        job=text("job"),
        city=text("city"),
        state=text("state", 10),
        zip=text("zip", 20),
        lat=coordinate("lat", 90),
        long=coordinate("long", 180),
        merchant_lat=coordinate("merch_lat", 90),
        merchant_long=coordinate("merch_long", 180),
        is_fraud=is_fraud == "1",
    )
