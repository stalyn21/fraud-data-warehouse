from pathlib import Path

import pytest

from fraud_dw.cli import main
from fraud_dw.db import Connection
from tests.conftest import KEY, Writer


@pytest.fixture(autouse=True)
def environment(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("CARD_HASH_KEY", KEY.decode())


def test_generate_and_run_twice(conn: Connection, tmp_path: Path) -> None:
    folder = tmp_path / "incoming"
    assert main(["generate", str(folder / "a.csv"), "--rows", "500"]) == 0
    for _ in range(2):
        assert main(["run", str(folder)]) == 0
    result = conn.execute("SELECT count(*) FROM dw.fact_transaction").fetchone()
    assert result == (500,)


def test_steps(conn: Connection, write_csv: Writer) -> None:
    folder = str(write_csv({}).parent)
    steps = (["migrate"], ["ingest", folder], ["load"], ["check"])
    assert [main(step) for step in steps] == [0, 0, 0, 0]


def test_failed_check_returns_error(conn: Connection, tmp_path: Path) -> None:
    assert main(["run", str(tmp_path)]) == 1


def test_errors_return_two(
    conn: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert main(["ingest", str(tmp_path / "missing")]) == 2
    monkeypatch.setenv("CARD_HASH_KEY", "short")
    assert main(["load"]) == 2
