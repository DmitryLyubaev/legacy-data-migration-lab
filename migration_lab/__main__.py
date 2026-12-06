"""Command-line entry point for the migration lab."""

import argparse
import os
from pathlib import Path
import sys

import psycopg

from .database import ImportConflict, isolated_schema, load_records, reconcile
from .report import dry_run_report, import_report, reconciliation_report
from .source import InputError, Snapshot, load_snapshot


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def main() -> int:
    parser = argparse.ArgumentParser(description="Migrate and reconcile a synthetic CSV snapshot.")
    commands = parser.add_subparsers(dest="command", required=True)
    for command, help_text in (
        ("dry-run", "Validate the CSVs and list the rows that would import."),
        ("import", "Import accepted rows in one PostgreSQL transaction."),
        ("reconcile", "Compare source and destination counts and balances."),
    ):
        subcommand = commands.add_parser(command, help=help_text)
        subcommand.add_argument("folder", type=Path, help="Directory containing the three CSVs.")
    commands.add_parser("demo", help="Run the complete demonstration in a disposable schema.")
    args = parser.parse_args()

    try:
        snapshot = load_snapshot(FIXTURES if args.command == "demo" else args.folder)
        if args.command == "dry-run":
            dry_run_report(snapshot)
            return 0

        dsn = os.environ.get("DATABASE_URL")
        if not dsn:
            raise RuntimeError("Set DATABASE_URL or run this command with Docker Compose.")
        with psycopg.connect(dsn, autocommit=True) as connection:
            if args.command == "import":
                import_report(snapshot, load_records(connection, snapshot))
                return 0
            if args.command == "reconcile":
                report = reconcile(connection, snapshot)
                reconciliation_report(snapshot, report)
                return 0 if report.matches else 1
            return _demo(connection, snapshot)
    except (InputError, ImportConflict, psycopg.Error, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


def _demo(connection: psycopg.Connection, snapshot: Snapshot) -> int:
    with isolated_schema(connection):
        print("1. Dry run")
        before = reconcile(connection, snapshot)
        dry_run_report(snapshot)
        if reconcile(connection, snapshot) != before:
            raise RuntimeError("Dry run changed the destination.")
        print("Dry run left destination tables untouched.")

        print("\n2. Import")
        import_report(snapshot, load_records(connection, snapshot), details=False)

        print("\n3. Repeat import")
        first = reconcile(connection, snapshot)
        replay = load_records(connection, snapshot)
        import_report(snapshot, replay, details=False)
        if any(replay.inserted) or reconcile(connection, snapshot) != first:
            raise RuntimeError("Repeat import changed the destination.")

        print("\n4. Reconcile")
        reconciliation_report(snapshot, first)
        if not first.matches:
            return 1

        print("\n5. Deliberately change the C001 payment from 25.00 to 26.00")
        with connection.transaction(force_rollback=True):
            connection.execute("UPDATE payments SET amount = 26.00 WHERE payment_id = 'P001'")
            tampered = reconcile(connection, snapshot)
            reconciliation_report(snapshot, tampered)
        if tampered.matches or reconcile(connection, snapshot) != first:
            raise RuntimeError("Deliberate mismatch was missed or the change was not rolled back.")
        print("Deliberate change rolled back.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
