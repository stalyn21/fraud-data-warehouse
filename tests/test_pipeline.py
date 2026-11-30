import threading
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from fraud_dw.config import ConfigError, Settings
from fraud_dw.db import LOCK_ID, Connection, connect, migrate, scalar
from fraud_dw.generate import generate
from fraud_dw.ingest import IngestError, ingest_file
from fraud_dw.load import load_warehouse
from fraud_dw.quality import run_checks
from tests.conftest import Writer


def count(conn: Connection, table: str) -> int:
    return int(scalar(conn, f"SELECT count(*) FROM {table}"))


def row(conn: Connection, query: str) -> tuple[Any, ...] | None:
    return conn.execute(query.encode()).fetchone()


def failures(conn: Connection) -> dict[str, int]:
    return {check.name: violations for check, violations in run_checks(conn)}


def test_migrations_run_once(conn: Connection) -> None:
    assert migrate(conn) == []


def test_loads_star_schema(conn: Connection, settings: Settings, write_csv: Writer) -> None:
    ingest_file(conn, write_csv({}), settings)
    assert load_warehouse(conn) == 1
    assert row(
        conn,
        "SELECT date_key, hour, amount, customer_age, is_fraud FROM dw.fact_transaction",
    ) == (20250110, 12, Decimal("10.50"), 34, False)
    # One degree of latitude is about 111.19 km.
    distance = scalar(conn, "SELECT distance_km FROM dw.fact_transaction")
    assert distance == pytest.approx(Decimal("111.19"), abs=Decimal("0.05"))
    assert row(conn, "SELECT iso_weekday, is_weekend, quarter FROM dw.dim_date") == (5, False, 1)
    assert failures(conn) == {}


def test_same_merchant_in_many_places_does_not_multiply_rows(
    conn: Connection, settings: Settings, write_csv: Writer
) -> None:
    rows = [{"trans_num": f"t{i}", "merch_lat": f"{30 + i}"} for i in range(5)]
    rows.append({"trans_num": "t9", "category": "travel"})
    ingest_file(conn, write_csv(*rows), settings)
    load_warehouse(conn)
    assert count(conn, "dw.fact_transaction") == 6
    assert count(conn, "dw.dim_merchant") == 2


def test_same_file_is_skipped_even_if_renamed(
    conn: Connection, settings: Settings, write_csv: Writer
) -> None:
    path = write_csv({})
    ingest_file(conn, path, settings)
    assert ingest_file(conn, path.rename(path.with_name("other.csv")), settings).skipped
    assert count(conn, "ops.file_load") == 1


def test_unchanged_rows_are_not_reprocessed(
    conn: Connection, settings: Settings, write_csv: Writer
) -> None:
    ingest_file(conn, write_csv({}), settings)
    load_warehouse(conn)
    overlap = write_csv({}, {"trans_num": "t2"}, name="second.csv")
    assert ingest_file(conn, overlap, settings).changed == 1
    assert load_warehouse(conn) == 1
    assert load_warehouse(conn) == 0
    assert count(conn, "dw.fact_transaction") == 2


def test_late_transactions_and_corrected_labels(
    conn: Connection, settings: Settings, write_csv: Writer
) -> None:
    ingest_file(conn, write_csv({}), settings)
    load_warehouse(conn)
    update = write_csv(
        {"is_fraud": "1"},
        {"trans_num": "late", "trans_date_trans_time": "2020-01-01 00:00:00"},
        name="update.csv",
    )
    ingest_file(conn, update, settings)
    assert failures(conn) == {"facts_match_source": 2}
    assert load_warehouse(conn) == 2
    assert scalar(conn, "SELECT is_fraud FROM dw.fact_transaction WHERE trans_num = 't1'")
    assert count(conn, "dw.fact_transaction") == 2
    assert "facts_match_source" not in failures(conn)


def test_last_duplicate_in_file_wins(
    conn: Connection, settings: Settings, write_csv: Writer
) -> None:
    result = ingest_file(conn, write_csv({"amt": "1.00"}, {"amt": "2.00"}), settings)
    assert (result.duplicates, result.changed) == (1, 1)
    assert scalar(conn, "SELECT amount FROM oltp.transaction") == Decimal("2.00")


def test_facts_keep_the_customer_version_of_their_time(
    conn: Connection, settings: Settings, write_csv: Writer
) -> None:
    moved = {"city": "Denver", "state": "CO", "zip": "80201"}
    newer = {"trans_num": "t2", "trans_date_trans_time": "2025-03-01 00:00:00", **moved}
    ingest_file(conn, write_csv(newer), settings)
    load_warehouse(conn)
    # The older version arrives later and must not become the current one.
    ingest_file(conn, write_csv({}, name="late.csv"), settings)
    load_warehouse(conn)
    versions = conn.execute(
        "SELECT f.trans_num, c.city, c.is_current, c.first_seen_at FROM dw.fact_transaction f "
        "JOIN dw.dim_customer c USING (customer_key) ORDER BY 1"
    ).fetchall()
    assert versions == [
        ("t1", "Houston", False, datetime(2025, 1, 10, 12, 30)),
        ("t2", "Denver", True, datetime(2025, 3, 1)),
    ]
    assert failures(conn) == {}


def test_correcting_the_card_updates_both_customers(
    conn: Connection, settings: Settings, write_csv: Writer
) -> None:
    ingest_file(conn, write_csv({}), settings)
    load_warehouse(conn)
    ingest_file(conn, write_csv({"cc_num": "4000000000000002"}, name="fix.csv"), settings)
    load_warehouse(conn)
    customers = conn.execute(
        "SELECT card_last4, is_current, last_seen_at IS NULL FROM dw.dim_customer ORDER BY 1"
    ).fetchall()
    assert customers == [("0001", False, True), ("0002", True, False)]
    assert failures(conn) == {}


def test_rejects_are_recorded_without_values(
    conn: Connection, settings: Settings, write_csv: Writer
) -> None:
    rows = [{"trans_num": f"t{i}"} for i in range(19)]
    ingest_file(conn, write_csv(*rows, {"amt": "-5"}), settings)
    assert row(conn, "SELECT line_number, reason FROM ops.rejected_row") == (21, "invalid amt")
    assert count(conn, "oltp.transaction") == 19


def test_too_many_rejects_roll_back_the_file(
    conn: Connection, settings: Settings, write_csv: Writer
) -> None:
    path = write_csv({}, {"trans_num": "t2", "amt": "-5"})
    with pytest.raises(IngestError, match=r"50\.0% of rows rejected"):
        ingest_file(conn, path, settings)
    assert count(conn, "oltp.transaction") == count(conn, "ops.file_load") == 0
    assert ingest_file(conn, path, replace(settings, max_reject_ratio=0.5)).changed == 1


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"a,b\n1,2\n", "missing columns"),
        (b"", "missing columns"),
        (b"\xff\xfe\x00", "not a valid UTF-8"),
    ],
)
def test_rejects_broken_files(
    conn: Connection, settings: Settings, tmp_path: Path, content: bytes, message: str
) -> None:
    path = tmp_path / "broken.csv"
    path.write_bytes(content)
    with pytest.raises(IngestError, match=message):
        ingest_file(conn, path, settings)
    assert count(conn, "ops.file_load") == 0


def test_rejects_file_without_rows(conn: Connection, settings: Settings, write_csv: Writer) -> None:
    with pytest.raises(IngestError, match="no rows"):
        ingest_file(conn, write_csv(), settings)


def test_personal_data_is_not_stored(
    conn: Connection, settings: Settings, write_csv: Writer
) -> None:
    ingest_file(conn, write_csv({}), settings)
    load_warehouse(conn)
    tables = conn.execute(
        "SELECT format('%I.%I', schemaname, tablename) FROM pg_tables "
        "WHERE schemaname IN ('ops', 'oltp', 'dw')"
    ).fetchall()
    assert len(tables) > 10
    for (table,) in tables:
        dump = str(conn.execute(f"SELECT t::text FROM {table} t".encode()).fetchall())
        for secret in ("4000000000000001", "Lovelace", "Secret Street"):
            assert secret not in dump, table


def test_failed_load_keeps_the_watermark(
    conn: Connection, settings: Settings, write_csv: Writer, monkeypatch: pytest.MonkeyPatch
) -> None:
    ingest_file(conn, write_csv({}), settings)
    with monkeypatch.context() as patch:
        patch.setattr("fraud_dw.load.read_sql", lambda _: "SELECT 1 / 0")
        with pytest.raises(Exception, match="division by zero"):
            load_warehouse(conn)
    assert count(conn, "ops.watermark") == 0
    assert load_warehouse(conn) == 1


def test_writers_wait_for_each_other(
    conn: Connection, settings: Settings, write_csv: Writer, url: str
) -> None:
    path = write_csv({})
    finished = threading.Event()

    def ingest() -> None:
        with connect(url) as other:
            ingest_file(other, path, settings)
        finished.set()

    worker = threading.Thread(target=ingest, daemon=True)
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_ID,))
        worker.start()
        assert not finished.wait(0.5)
    assert finished.wait(10)
    worker.join()


def test_quality_detects_tampering(conn: Connection, settings: Settings, write_csv: Writer) -> None:
    assert failures(conn) == {"warehouse_is_not_empty": 1}
    ingest_file(conn, write_csv({}, {"trans_num": "t2"}), settings)
    load_warehouse(conn)
    conn.execute("UPDATE dw.fact_transaction SET amount = 1, hour = 1 WHERE trans_num = 't1'")
    conn.execute("DELETE FROM dw.fact_transaction WHERE trans_num = 't2'")
    conn.execute("UPDATE dw.dim_customer SET is_current = false")
    assert failures(conn) == {
        "facts_match_source": 2,
        "derived_date_is_consistent": 1,
        "one_current_version_per_customer": 1,
    }


def test_quality_detects_implausible_data(
    conn: Connection, settings: Settings, write_csv: Writer
) -> None:
    future = {"trans_date_trans_time": "2999-01-01 00:00:00", "is_fraud": "1"}
    ingest_file(conn, write_csv(future), settings)
    load_warehouse(conn)
    assert failures(conn) == {
        "no_future_transactions": 1,
        "plausible_customer_age": 1,
        "plausible_fraud_rate": 1,
    }


def test_features_only_use_the_past(
    conn: Connection, settings: Settings, write_csv: Writer
) -> None:
    times = ["01-01 10:00:00", "01-01 12:00:00", "01-01 12:00:00", "01-03 00:00:00"]
    rows = [
        {"trans_num": f"t{i}", "trans_date_trans_time": f"2025-{time}", "amt": "10"}
        for i, time in enumerate(times)
    ]
    ingest_file(conn, write_csv(*rows), settings)
    load_warehouse(conn)
    features = conn.execute(
        "SELECT transactions_24h, amount_24h FROM mart.transaction_features ORDER BY trans_num"
    ).fetchall()
    assert features == [(0, 0), (1, 10), (1, 10), (0, 0)]


def test_marts_aggregate_fraud(conn: Connection, settings: Settings, write_csv: Writer) -> None:
    ingest_file(conn, write_csv({}, {"trans_num": "t2", "is_fraud": "1", "amt": "30"}), settings)
    load_warehouse(conn)
    assert row(conn, "SELECT * FROM mart.fraud_daily") == (
        date(2025, 1, 10), 2, 1, Decimal("40.50"), Decimal("30.00"), Decimal("50.000"),
    )  # fmt: skip
    assert row(conn, "SELECT category, frauds FROM mart.fraud_by_category") == ("shopping_net", 1)
    assert row(conn, "SELECT hour, frauds FROM mart.fraud_by_hour") == (12, 1)


def test_generated_files_load_cleanly_and_are_reproducible(
    conn: Connection, settings: Settings, tmp_path: Path
) -> None:
    paths = [tmp_path / name for name in ("a.csv", "b.csv")]
    for path in paths:
        generate(path, 2000, 7, date(2025, 1, 1), 10)
    assert paths[0].read_bytes() == paths[1].read_bytes()
    result = ingest_file(conn, paths[0], settings)
    assert (result.changed, result.rejected) == (2000, [])
    load_warehouse(conn)
    assert failures(conn) == {}


def test_settings_hide_secrets_and_reject_bad_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:secret@host/db")
    monkeypatch.setenv("CARD_HASH_KEY", "k" * 32)
    assert "secret" not in repr(Settings.from_env())
    for name, value in (
        ("MAX_REJECT_RATIO", "nan"),
        ("MAX_REJECT_RATIO", "x"),
        ("CARD_HASH_KEY", "short"),
        ("DATABASE_URL", ""),
    ):
        with monkeypatch.context() as patch, pytest.raises(ConfigError, match=name):
            patch.setenv(name, value)
            Settings.from_env()
