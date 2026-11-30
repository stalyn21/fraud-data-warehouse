import logging
from dataclasses import dataclass
from typing import Literal

from fraud_dw.db import Connection, lock, scalar

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Check:
    name: str
    severity: Literal["error", "warning"]
    query: str  # Returns the number of violations.


CHECKS = (
    Check(
        "warehouse_is_not_empty",
        "error",
        "SELECT (NOT EXISTS (SELECT 1 FROM dw.fact_transaction))::int",
    ),
    Check(
        "facts_match_source",
        "error",
        """
        SELECT count(*)
        FROM oltp.transaction t FULL JOIN dw.fact_transaction f USING (trans_num)
        WHERE (t.customer_version_id, t.merchant_id, t.occurred_at, t.amount, t.is_fraud)
           IS DISTINCT FROM
              (f.customer_key, f.merchant_key, f.occurred_at, f.amount, f.is_fraud)
        """,
    ),
    Check(
        "derived_date_is_consistent",
        "error",
        """
        SELECT count(*) FROM dw.fact_transaction f JOIN dw.dim_date d USING (date_key)
        WHERE d.date <> f.occurred_at::date OR f.hour <> extract(hour FROM f.occurred_at)
        """,
    ),
    Check(
        "one_current_version_per_customer",
        "error",
        """
        SELECT count(*) FROM (
            SELECT 1 FROM dw.dim_customer GROUP BY customer_id
            HAVING count(last_seen_at) > 0 AND count(*) FILTER (WHERE is_current) <> 1
        ) broken
        """,
    ),
    Check(
        "no_future_transactions",
        "error",
        "SELECT count(*) FROM dw.fact_transaction WHERE occurred_at > now() + interval '1 day'",
    ),
    Check(
        "plausible_customer_age",
        "warning",
        "SELECT count(*) FROM dw.fact_transaction WHERE customer_age NOT BETWEEN 13 AND 110",
    ),
    Check(
        "plausible_fraud_rate",
        "warning",
        "SELECT (coalesce(avg(is_fraud::int), 0) > 0.05)::int FROM dw.fact_transaction",
    ),
)


def run_checks(conn: Connection) -> list[tuple[Check, int]]:
    """Run and record every check, and return the ones with violations."""
    failed: list[tuple[Check, int]] = []
    with conn.transaction():
        lock(conn)
        for check in CHECKS:
            violations = int(scalar(conn, check.query))
            conn.execute(
                "INSERT INTO ops.quality_result (check_name, severity, violations) "
                "VALUES (%s, %s, %s)",
                (check.name, check.severity, violations),
            )
            if violations:
                failed.append((check, violations))
                level = logging.ERROR if check.severity == "error" else logging.WARNING
                log.log(level, "quality: %s violations=%d", check.name, violations)
            else:
                log.info("quality: %s ok", check.name)
    return failed
