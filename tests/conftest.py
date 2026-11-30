import csv
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from psycopg.conninfo import conninfo_to_dict

from fraud_dw.config import Settings
from fraud_dw.db import Connection, connect, migrate

KEY = b"test-key-with-at-least-32-characters"
Writer = Callable[..., Path]

BASE = {
    "trans_date_trans_time": "2025-01-10 12:30:00",
    "cc_num": "4000000000000001",
    "merchant": "fraud_Acme",
    "category": "shopping_net",
    "amt": "10.50",
    "first": "Ada",
    "last": "Lovelace",
    "gender": "F",
    "street": "1 Secret Street",
    "city": "Houston",
    "state": "TX",
    "zip": "77001",
    "lat": "29.76",
    "long": "-95.36",
    "city_pop": "100",
    "job": "Engineer",
    "dob": "1990-01-11",
    "trans_num": "t1",
    "unix_time": "0",
    "merch_lat": "30.76",
    "merch_long": "-95.36",
    "is_fraud": "0",
}


@pytest.fixture
def url() -> str:
    value = os.environ.get("TEST_DATABASE_URL")
    if not value:
        pytest.fail("TEST_DATABASE_URL is required")
    # Tests drop every schema, so they refuse to run against any other database.
    if not str(conninfo_to_dict(value).get("dbname", "")).endswith("_test"):
        pytest.fail("the test database name must end with _test")
    return value


@pytest.fixture
def settings(url: str) -> Settings:
    return Settings(url, KEY)


@pytest.fixture
def conn(url: str) -> Iterator[Connection]:
    with connect(url) as connection:
        connection.execute("DROP SCHEMA IF EXISTS mart, dw, oltp, ops CASCADE")
        migrate(connection)
        yield connection


@pytest.fixture
def write_csv(tmp_path: Path) -> Writer:
    def write(*rows: dict[str, Any], name: str = "data.csv") -> Path:
        path = tmp_path / name
        with path.open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, BASE.keys())
            writer.writeheader()
            writer.writerows({**BASE, **row} for row in rows)
        return path

    return write
