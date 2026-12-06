"""Terminal reports for validation, import, and reconciliation."""

from collections.abc import Iterable
from decimal import Decimal

from .database import ImportResult, Reconciliation, Totals
from .source import TABLES, ZERO, Snapshot, sum_amounts


def dry_run_report(snapshot: Snapshot) -> None:
    print("Would import")
    for table in TABLES:
        for record_id, row in getattr(snapshot, table).items():
            print(f"  {table}.csv:{row.line}  {record_id}")
    source_report(snapshot)


def source_report(snapshot: Snapshot, *, details: bool = True) -> None:
    accepted = sum(len(getattr(snapshot, table)) for table in TABLES)
    rejected = len(snapshot.rejected)
    print(f"{accepted + rejected} source rows: {accepted} accepted, {rejected} rejected")
    if not details or not rejected:
        return

    print("Rejected rows")
    for row in snapshot.rejected:
        amount = ""
        if row.file in ("invoices.csv", "payments.csv"):
            if row.amount is not None:
                amount = f" [amount {row.amount:f}]"
            elif row.amount_text is None:
                amount = " [amount unavailable in malformed row]"
            elif row.amount_text == "":
                amount = " [amount missing]"
            else:
                amount = f" [unparseable amount {row.amount_text!r}]"
        print(f"  {row.file}:{row.line}  {row.reason}{amount}")

    for file in ("invoices.csv", "payments.csv"):
        rows = [row for row in snapshot.rejected if row.file == file]
        total = sum_amounts(row.amount for row in rows if row.amount is not None)
        unknown = sum(row.amount is None for row in rows)
        print(f"  {file} rejected amounts: {total:f} parseable, {unknown} unavailable or invalid")


def import_report(snapshot: Snapshot, result: ImportResult, *, details: bool = True) -> None:
    print(f"Import: {sum(result.inserted)} inserted, {sum(result.unchanged)} already present")
    for table, inserted, unchanged in zip(TABLES, result.inserted, result.unchanged, strict=True):
        print(f"  {table}: {inserted} inserted, {unchanged} already present")
    source_report(snapshot, details=details)


def reconciliation_report(snapshot: Snapshot, report: Reconciliation) -> None:
    print(f"Reconciliation: {'PASS' if report.matches else 'MISMATCH'}")
    _grid(("Records", "Source", "Target"), zip(TABLES, report.source_counts, report.target_counts))
    print()
    print("Per customer (accepted source / PostgreSQL)")
    headers = ("Customer", "Invoices", "Payments", "Invoiced", "Paid", "Outstanding", "Status")
    rows = []
    zero = Totals(0, 0, ZERO, ZERO)
    for customer_id in sorted(report.source.keys() | report.target.keys()):
        source = report.source.get(customer_id)
        target = report.target.get(customer_id)
        left, right = source or zero, target or zero
        if source is None:
            status = "EXTRA IN TARGET"
        elif target is None:
            status = "MISSING IN TARGET"
        else:
            status = "OK" if source == target else "MISMATCH"
        rows.append(
            (
                customer_id,
                f"{left.invoice_count} / {right.invoice_count}",
                f"{left.payment_count} / {right.payment_count}",
                _pair(left.invoice_total, right.invoice_total),
                _pair(left.payment_total, right.payment_total),
                _pair(left.balance, right.balance),
                status,
            )
        )
    _grid(headers, rows)
    source_report(snapshot)


def _pair(source: Decimal, target: Decimal) -> str:
    return f"{source:.2f} / {target:.2f}"


def _grid(headers: tuple[str, ...], rows: Iterable[Iterable[object]]) -> None:
    cells = [headers, *(tuple(map(str, row)) for row in rows)]
    widths = [max(map(len, column)) for column in zip(*cells, strict=True)]
    for label, *values in cells:
        columns = [label.ljust(widths[0])]
        columns.extend(value.rjust(width) for value, width in zip(values, widths[1:], strict=True))
        print("  ".join(columns))
