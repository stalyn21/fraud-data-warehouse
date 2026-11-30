import logging

from fraud_dw.db import Connection, lock, read_sql, scalar

log = logging.getLogger(__name__)
WATERMARK = "dw.fact_transaction"


def load_warehouse(conn: Connection) -> int:
    """Load OLTP changes after the watermark and advance it in the same transaction.

    The watermark follows arrival order instead of event time, so late transactions
    and corrected fraud labels are picked up.
    """
    with conn.transaction():
        lock(conn)
        low = scalar(conn, "SELECT value FROM ops.watermark WHERE name = %s", (WATERMARK,)) or 0
        conn.execute(
            "CREATE TEMP TABLE changed ON COMMIT DROP AS "
            "SELECT * FROM oltp.transaction WHERE change_seq > %s",
            (low,),
        )
        conn.execute("ANALYZE changed")
        rows = int(scalar(conn, "SELECT count(*) FROM changed"))
        if rows:
            conn.execute(read_sql("load.sql").encode())
            conn.execute(
                "INSERT INTO ops.watermark SELECT %s, max(change_seq) FROM changed "
                "ON CONFLICT (name) DO UPDATE SET value = excluded.value",
                (WATERMARK,),
            )
    log.info("warehouse: rows=%d", rows)
    return rows
