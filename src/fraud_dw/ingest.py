import csv
import hashlib
import logging
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from fraud_dw.config import Settings
from fraud_dw.db import Connection, lock, read_sql, scalar
from fraud_dw.validation import REQUIRED_COLUMNS, Row, RowError, parse_row

log = logging.getLogger(__name__)

CREATE_STAGED = """
CREATE TEMP TABLE staged (
    line_number integer, trans_num text, occurred_at timestamp, card_token text,
    card_last4 text, merchant text, category text, amount numeric(10, 2), gender text,
    birth_date date, job text, city text, state text, zip text,
    lat numeric(9, 6), long numeric(9, 6),
    merchant_lat numeric(9, 6), merchant_long numeric(9, 6), is_fraud boolean
) ON COMMIT DROP
"""


class IngestError(Exception):
    pass


@dataclass
class IngestResult:
    file_name: str
    skipped: bool = False
    read: int = 0
    duplicates: int = 0
    changed: int = 0
    rejected: list[tuple[int, str]] = field(default_factory=list)


def file_sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _valid_rows(path: Path, key: bytes, result: IngestResult) -> Iterator[Row]:
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        missing = REQUIRED_COLUMNS - set(reader.fieldnames or ())
        if missing:
            raise IngestError(f"{path.name}: missing columns: {', '.join(sorted(missing))}")
        for raw in reader:
            result.read += 1
            try:
                row = parse_row(raw, reader.line_num, key)
            except RowError as error:
                result.rejected.append((reader.line_num, str(error)))
            else:
                yield row


def ingest_file(conn: Connection, path: Path, settings: Settings) -> IngestResult:
    """Load one CSV atomically. Files already loaded are skipped by checksum."""
    result = IngestResult(path.name)
    checksum = file_sha256(path)
    with conn.transaction():
        lock(conn)
        if scalar(conn, "SELECT 1 FROM ops.file_load WHERE sha256 = %s", (checksum,)):
            result.skipped = True
            log.info("%s: already loaded, skipped", path.name)
            return result

        conn.execute(CREATE_STAGED)
        try:
            with conn.cursor() as cursor, cursor.copy("COPY staged FROM STDIN") as copy:
                for row in _valid_rows(path, settings.card_hash_key, result):
                    copy.write_row(row)
        except (UnicodeDecodeError, csv.Error) as error:
            raise IngestError(f"{path.name}: not a valid UTF-8 CSV file") from error

        if result.read == 0:
            raise IngestError(f"{path.name}: file has no rows")
        ratio = len(result.rejected) / result.read
        if ratio > settings.max_reject_ratio:
            first_line, reason = result.rejected[0]
            raise IngestError(
                f"{path.name}: {ratio:.1%} of rows rejected "
                f"(limit {settings.max_reject_ratio:.1%}); line {first_line}: {reason}"
            )

        conn.execute(read_sql("ingest.sql").encode())
        unique_rows = int(scalar(conn, "SELECT count(*) FROM batch"))
        result.duplicates = result.read - len(result.rejected) - unique_rows
        result.changed = conn.execute(read_sql("ingest_transactions.sql").encode()).rowcount

        file_load_id = scalar(
            conn,
            "INSERT INTO ops.file_load (file_name, sha256, rows_read, rows_rejected, "
            "rows_duplicate, rows_changed) VALUES (%s, %s, %s, %s, %s, %s) RETURNING file_load_id",
            (
                path.name,
                checksum,
                result.read,
                len(result.rejected),
                result.duplicates,
                result.changed,
            ),
        )
        with conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO ops.rejected_row VALUES (%s, %s, %s)",
                [(file_load_id, line, reason) for line, reason in result.rejected],
            )
    log.info(
        "%s: read=%d changed=%d duplicates=%d rejected=%d",
        path.name,
        result.read,
        result.changed,
        result.duplicates,
        len(result.rejected),
    )
    return result
