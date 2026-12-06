from datetime import date
from decimal import Decimal

import pytest

from migration_lab.source import InputError, load_snapshot, sum_amounts


def test_snapshot_accounts_for_every_row(demo_files):
    snapshot = load_snapshot(demo_files)
    assert set(snapshot.customers) == {"C001", "C002", "C003"}
    assert set(snapshot.invoices) == {"I001", "I002", "I003"}
    assert set(snapshot.payments) == {"P001", "P002", "P003", "P004"}
    assert snapshot.invoices["I001"].record.invoice_date == date(2024, 3, 4)
    assert snapshot.invoices["I001"].record.amount == Decimal("100.00")
    rejected = {(row.file, row.line): row for row in snapshot.rejected}
    assert len(rejected) == 9
    for line in (5, 6):
        assert "duplicate customer_id C-DUP" in rejected["customers.csv", line].reason
    assert "YYYY-MM-DD" in rejected["invoices.csv", 5].reason
    assert "missing or rejected customer" in rejected["invoices.csv", 6].reason
    assert "missing or rejected invoice" in rejected["payments.csv", 6].reason
    assert "missing or rejected invoice" in rejected["payments.csv", 7].reason
    assert rejected["payments.csv", 8].amount is None
    assert rejected["payments.csv", 8].amount_text == "oops"
    assert rejected["payments.csv", 9].amount == Decimal("5.125")
    assert rejected["payments.csv", 10].amount == Decimal("1000000000000.00")


def test_bom_multiline_cells_and_malformed_rows_keep_source_lines(tmp_path, demo_files):
    for file in ("invoices.csv", "payments.csv"):
        (tmp_path / file).write_bytes((demo_files / file).read_bytes())
    (tmp_path / "customers.csv").write_text(
        'customer_id,name\nC001,"Fixture\nOne"\nC002,Fixture Two,extra\n\n',
        encoding="utf-8-sig",
        newline="\r\n",
    )
    snapshot = load_snapshot(tmp_path)
    assert snapshot.customers["C001"].line == 2
    assert snapshot.customers["C001"].record.name == "Fixture\nOne"
    assert [(r.line, r.reason) for r in snapshot.rejected if r.file == "customers.csv"] == [
        (4, "expected 2 columns, found 3"),
        (5, "expected 2 columns, found 0"),
    ]


def test_invalid_header_and_broken_csv_stop_the_snapshot(tmp_path):
    customers = tmp_path / "customers.csv"
    customers.write_text("name,customer_id\n", encoding="utf-8")
    with pytest.raises(InputError, match=r"customers\.csv:1.*header"):
        load_snapshot(tmp_path)

    customers.write_text('customer_id,name\nC001,"Unclosed\n', encoding="utf-8")
    with pytest.raises(InputError, match=r"customers\.csv:2.*CSV"):
        load_snapshot(tmp_path)


def test_malformed_financial_row_does_not_contribute_a_partial_amount(tmp_path, demo_files):
    for file in ("customers.csv", "invoices.csv"):
        (tmp_path / file).write_bytes((demo_files / file).read_bytes())
    (tmp_path / "payments.csv").write_text(
        "payment_id,invoice_id,payment_date,amount\nP001,I001,2024-03-08,1,234.56\n",
        encoding="utf-8",
    )
    snapshot = load_snapshot(tmp_path)
    (rejected,) = [row for row in snapshot.rejected if row.file == "payments.csv"]
    assert rejected.line == 2
    assert rejected.reason == "expected 4 columns, found 5"
    assert rejected.amount is None
    assert rejected.amount_text is None


def test_rejected_amounts_can_be_summed_exactly():
    assert sum_amounts([Decimal("1" + "0" * 40), Decimal("0.003")]) == Decimal(
        "1" + "0" * 40 + ".003"
    )
