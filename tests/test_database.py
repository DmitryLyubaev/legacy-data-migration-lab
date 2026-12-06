from dataclasses import replace
from decimal import Decimal

import psycopg
import pytest

from migration_lab.database import ImportConflict, isolated_schema, load_records, reconcile
from migration_lab.source import load_snapshot


@pytest.fixture
def destination(pg_url):
    with psycopg.connect(pg_url, autocommit=True) as connection:
        with isolated_schema(connection):
            yield connection


def test_import_replay_and_reconciliation(destination, demo_files):
    snapshot = load_snapshot(demo_files)
    before = reconcile(destination, snapshot)
    assert not before.matches
    assert before.target_counts == (0, 0, 0)

    first = load_records(destination, snapshot)
    assert first.inserted == (3, 3, 4)
    assert first.unchanged == (0, 0, 0)
    report = reconcile(destination, snapshot)
    assert report.matches
    assert report.target_counts == (3, 3, 4)
    assert report.target["C001"].balance == Decimal("75.00")
    assert report.target["C002"].invoice_count == 2
    assert report.target["C002"].payment_count == 3
    assert report.target["C002"].invoice_total == Decimal("100.00")
    assert report.target["C002"].payment_total == Decimal("45.00")
    assert report.target["C003"].balance == Decimal("0.00")

    replay = load_records(destination, snapshot)
    assert replay.inserted == (0, 0, 0)
    assert replay.unchanged == (3, 3, 4)
    assert reconcile(destination, snapshot) == report


def test_conflicting_replay_rolls_back_rows_already_inserted(destination, demo_files):
    snapshot = load_snapshot(demo_files)
    load_records(destination, snapshot)
    original = snapshot.customers["C001"]
    payment = snapshot.payments["P001"]
    changed = replace(
        snapshot,
        customers={
            "C009": replace(original, record=replace(original.record, customer_id="C009")),
            **snapshot.customers,
        },
        payments={
            **snapshot.payments,
            "P001": replace(payment, record=replace(payment.record, amount=Decimal("26.00"))),
        },
    )
    with pytest.raises(ImportConflict, match=r"payments\.csv:2.*P001"):
        load_records(destination, changed)
    assert destination.execute(
        "SELECT count(*) FROM customers WHERE customer_id = 'C009'"
    ).fetchone() == (0,)
    assert reconcile(destination, snapshot).matches


def test_existing_rows_stay_locked_until_import_commits(destination, pg_url, demo_files):
    snapshot = load_snapshot(demo_files)
    load_records(destination, snapshot)
    schema = destination.execute("SHOW search_path").fetchone()[0]
    with psycopg.connect(pg_url, autocommit=True) as writer:
        writer.execute("SELECT set_config('search_path', %s, false)", (schema,))
        writer.execute("SET lock_timeout = '250ms'")
        with destination.transaction():
            assert load_records(destination, snapshot).unchanged == (3, 3, 4)
            with pytest.raises(psycopg.errors.LockNotAvailable):
                writer.execute("UPDATE payments SET amount = 26.00 WHERE payment_id = 'P001'")
        assert reconcile(destination, snapshot).matches


def test_constraints_and_destination_mismatches(destination, demo_files):
    snapshot = load_snapshot(demo_files)
    load_records(destination, snapshot)
    with pytest.raises(psycopg.errors.UniqueViolation):
        destination.execute("INSERT INTO customers VALUES ('C001', 'Duplicate')")
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        destination.execute("INSERT INTO payments VALUES ('PX', 'MISSING', '2024-03-01', 1)")

    with destination.transaction(force_rollback=True):
        destination.execute("UPDATE payments SET amount = 26.00 WHERE payment_id = 'P001'")
        destination.execute("INSERT INTO customers VALUES ('CX', 'Extra fixture')")
        report = reconcile(destination, snapshot)
        assert not report.matches
        assert report.source["C001"].balance == Decimal("75.00")
        assert report.target["C001"].balance == Decimal("74.00")
        assert "CX" in report.target and "CX" not in report.source
    assert reconcile(destination, snapshot).matches
