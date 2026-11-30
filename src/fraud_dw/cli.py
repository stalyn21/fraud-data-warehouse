import argparse
import logging
import sys
from datetime import date
from pathlib import Path

import psycopg

from fraud_dw.config import ConfigError, Settings
from fraud_dw.db import Connection, connect, migrate
from fraud_dw.generate import generate
from fraud_dw.ingest import IngestError, ingest_file
from fraud_dw.load import load_warehouse
from fraud_dw.quality import run_checks

log = logging.getLogger("fraud_dw")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fraud-dw")
    commands = parser.add_subparsers(dest="command", required=True)

    sample = commands.add_parser("generate", help="write a synthetic CSV file")
    sample.add_argument("path", type=Path)
    sample.add_argument("--rows", type=int, default=10_000)
    sample.add_argument("--seed", type=int, default=1)
    sample.add_argument("--start", type=date.fromisoformat, default=date(2025, 1, 1))
    sample.add_argument("--days", type=int, default=30)

    commands.add_parser("migrate", help="apply database migrations")
    for name, text in (
        ("ingest", "load the CSV files of a folder"),
        ("run", "migrate, ingest, load and check"),
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument("folder", type=Path)
    commands.add_parser("load", help="update the warehouse")
    commands.add_parser("check", help="run data quality checks")
    return parser


def _ingest(conn: Connection, folder: Path, settings: Settings) -> None:
    if not folder.is_dir():
        raise IngestError(f"{folder} is not a folder")
    paths = sorted(folder.glob("*.csv"))
    if not paths:
        log.warning("no CSV files in %s", folder)
    for path in paths:
        ingest_file(conn, path, settings)


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        if args.command == "generate":
            generate(args.path, args.rows, args.seed, args.start, args.days)
            return 0
        settings = Settings.from_env()
        with connect(settings.database_url) as conn:
            if args.command in ("migrate", "run"):
                log.info("migrations applied: %s", migrate(conn) or "none")
            if args.command in ("ingest", "run"):
                _ingest(conn, args.folder, settings)
            if args.command in ("load", "run"):
                load_warehouse(conn)
            if args.command in ("check", "run"):
                failed = run_checks(conn)
                return int(any(check.severity == "error" for check, _ in failed))
    except (ConfigError, IngestError, psycopg.Error) as error:
        log.error("%s", error)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
