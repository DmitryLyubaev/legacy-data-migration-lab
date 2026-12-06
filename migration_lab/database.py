"""Transactional loading and independent PostgreSQL reconciliation."""

from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import astuple, dataclass, fields
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from psycopg import Connection, sql

from .source import Accepted, Customer, Invoice, Payment, Snapshot, ZERO


Counts = tuple[int, int, int]


class ImportConflict(ValueError):
    """A legacy ID is already stored with different values."""


@dataclass(frozen=True)
class ImportResult:
    inserted: Counts
    unchanged: Counts


@dataclass(frozen=True)
class Totals:
    invoice_count: int
    payment_count: int
    invoice_total: Decimal
    payment_total: Decimal

    @property
    def balance(self) -> Decimal:
        return self.invoice_total - self.payment_total


@dataclass(frozen=True)
class Reconciliation:
    source: dict[str, Totals]
    target: dict[str, Totals]

    @property
    def matches(self) -> bool:
        return self.source == self.target

    @property
    def source_counts(self) -> Counts:
        return _counts(self.source)

    @property
    def target_counts(self) -> Counts:
        return _counts(self.target)


def load_records(connection: Connection, snapshot: Snapshot) -> ImportResult:
    with connection.transaction():
        customers = _insert_table(connection, "customers", Customer, snapshot.customers)
        invoices = _insert_table(connection, "invoices", Invoice, snapshot.invoices)
        payments = _insert_table(connection, "payments", Payment, snapshot.payments)
    return ImportResult(
        (customers, invoices, payments),
        (
            len(snapshot.customers) - customers,
            len(snapshot.invoices) - invoices,
            len(snapshot.payments) - payments,
        ),
    )


def _insert_table(
    connection: Connection,
    table: str,
    record_type: type,
    records: dict[str, Accepted],
) -> int:
    columns = [sql.Identifier(field.name) for field in fields(record_type)]
    column_list = sql.SQL(", ").join(columns)
    table_name = sql.Identifier(table)
    placeholders = sql.SQL(", ").join(sql.Placeholder() for _ in columns)
    insert = sql.SQL(
        "INSERT INTO {} ({}) VALUES ({}) ON CONFLICT ({}) DO NOTHING RETURNING 1"
    ).format(table_name, column_list, placeholders, columns[0])
    select = sql.SQL("SELECT {} FROM {} WHERE {} = %s FOR SHARE").format(
        column_list, table_name, columns[0]
    )

    inserted = 0
    # Keep verified rows stable until commit, using a consistent order across imports.
    for record_id, accepted in sorted(records.items()):
        values = astuple(accepted.record)
        if connection.execute(insert, values).fetchone() is not None:
            inserted += 1
        elif connection.execute(select, (record_id,)).fetchone() != values:
            raise ImportConflict(
                f"{table}.csv:{accepted.line}: {record_id!r} already exists "
                "with different values; import rolled back"
            )
    return inserted


def _counts(customers: dict[str, Totals]) -> Counts:
    return (
        len(customers),
        sum(row.invoice_count for row in customers.values()),
        sum(row.payment_count for row in customers.values()),
    )


def _source_totals(snapshot: Snapshot) -> dict[str, Totals]:
    invoices: dict[str, list[Decimal]] = defaultdict(list)
    payments: dict[str, list[Decimal]] = defaultdict(list)
    for row in snapshot.invoices.values():
        invoices[row.record.customer_id].append(row.record.amount)
    for row in snapshot.payments.values():
        invoice = snapshot.invoices[row.record.invoice_id].record
        payments[invoice.customer_id].append(row.record.amount)
    return {
        customer_id: Totals(
            len(invoices[customer_id]),
            len(payments[customer_id]),
            sum(invoices[customer_id], ZERO),
            sum(payments[customer_id], ZERO),
        )
        for customer_id in snapshot.customers
    }


def reconcile(connection: Connection, snapshot: Snapshot) -> Reconciliation:
    # Aggregate each side of the invoice-payment relationship independently.
    rows = connection.execute(
        """
        WITH invoice_totals AS (
            SELECT customer_id, count(*) AS row_count, sum(amount) AS total
            FROM invoices GROUP BY customer_id
        ),
        payment_totals AS (
            SELECT i.customer_id, count(*) AS row_count, sum(p.amount) AS total
            FROM payments p JOIN invoices i USING (invoice_id)
            GROUP BY i.customer_id
        )
        SELECT c.customer_id,
               coalesce(i.row_count, 0), coalesce(p.row_count, 0),
               coalesce(i.total, 0.00), coalesce(p.total, 0.00)
        FROM customers c
        LEFT JOIN invoice_totals i USING (customer_id)
        LEFT JOIN payment_totals p USING (customer_id)
        """
    )
    target = {
        customer_id: Totals(invoice_count, payment_count, invoice_total, payment_total)
        for customer_id, invoice_count, payment_count, invoice_total, payment_total in rows
    }
    return Reconciliation(_source_totals(snapshot), target)


@contextmanager
def isolated_schema(connection: Connection) -> Iterator[str]:
    """Create disposable lab tables on an autocommit connection."""
    schema = f"lab_{uuid4().hex}"
    identifier = sql.Identifier(schema)
    ddl = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    with connection.transaction():
        previous_path = connection.execute("SHOW search_path").fetchone()[0]
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(identifier))
        connection.execute("SELECT set_config('search_path', %s, false)", (schema,))
        connection.execute(ddl)
    try:
        yield schema
    finally:
        with connection.transaction():
            connection.execute("SELECT set_config('search_path', %s, false)", (previous_path,))
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(identifier))
