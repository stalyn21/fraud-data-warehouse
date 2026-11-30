from importlib.resources import files
from typing import Any

import psycopg

# Every writer takes this lock, so change_seq values become visible in order
# and the watermark can never skip rows from an uncommitted transaction.
LOCK_ID = 7_214_001

Connection = psycopg.Connection[tuple[Any, ...]]


def connect(url: str) -> Connection:
    return psycopg.connect(url, autocommit=True)


def lock(conn: Connection) -> None:
    """Serialize writers until the current transaction ends."""
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_ID,))


def scalar(conn: Connection, query: str, params: tuple[Any, ...] = ()) -> Any:
    row = conn.execute(query.encode(), params or None).fetchone()
    return row[0] if row else None


def read_sql(name: str) -> str:
    return files("fraud_dw").joinpath("sql", name).read_text(encoding="utf-8")


def migrate(conn: Connection) -> list[str]:
    """Apply pending migrations in one transaction and return their names."""
    applied: list[str] = []
    folder = files("fraud_dw").joinpath("sql", "migrations")
    with conn.transaction():
        lock(conn)
        conn.execute("CREATE SCHEMA IF NOT EXISTS ops")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS ops.schema_migration ("
            "name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        done = {row[0] for row in conn.execute("SELECT name FROM ops.schema_migration")}
        names = sorted(item.name for item in folder.iterdir() if item.name.endswith(".sql"))
        for name in names:
            if name in done:
                continue
            conn.execute(read_sql(f"migrations/{name}").encode())
            conn.execute("INSERT INTO ops.schema_migration (name) VALUES (%s)", (name,))
            applied.append(name)
    return applied
