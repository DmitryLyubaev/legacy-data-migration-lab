"""Read and validate the three files without accessing PostgreSQL."""

from collections import Counter
from collections.abc import Callable, Iterable
import csv
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext
from pathlib import Path
import re
from typing import Generic, TypeVar


CENT = Decimal("0.01")
ZERO = Decimal("0.00")
AMOUNT_LIMIT = Decimal("1000000000000")
DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
AMOUNT_PATTERN = re.compile(r"[+-]?[0-9]+(?:\.[0-9]+)?")
TABLES = ("customers", "invoices", "payments")
Record = TypeVar("Record")


class InputError(ValueError):
    """The snapshot could not be read as three well-formed CSV files."""


@dataclass(frozen=True)
class Customer:
    customer_id: str
    name: str


@dataclass(frozen=True)
class Invoice:
    invoice_id: str
    customer_id: str
    invoice_date: date
    amount: Decimal


@dataclass(frozen=True)
class Payment:
    payment_id: str
    invoice_id: str
    payment_date: date
    amount: Decimal


@dataclass(frozen=True)
class Accepted(Generic[Record]):
    line: int
    record: Record


@dataclass(frozen=True)
class Rejected:
    file: str
    line: int
    reason: str
    amount: Decimal | None
    amount_text: str | None


@dataclass(frozen=True)
class Snapshot:
    customers: dict[str, Accepted[Customer]]
    invoices: dict[str, Accepted[Invoice]]
    payments: dict[str, Accepted[Payment]]
    rejected: tuple[Rejected, ...]


def load_snapshot(folder: Path) -> Snapshot:
    rejected: list[Rejected] = []

    def customer(cells, amount):
        customer_id, name = cells
        if not name or "\x00" in name:
            raise ValueError("name is required and cannot contain NUL")
        return Customer(customer_id, name.replace("\r\n", "\n").replace("\r", "\n"))

    def invoice(cells, amount):
        invoice_id, customer_id, invoice_date, _ = cells
        if customer_id not in customers:
            raise ValueError(f"missing or rejected customer {customer_id!r}")
        return Invoice(invoice_id, customer_id, _date(invoice_date), _money(amount))

    def payment(cells, amount):
        payment_id, invoice_id, payment_date, _ = cells
        if invoice_id not in invoices:
            raise ValueError(f"missing or rejected invoice {invoice_id!r}")
        return Payment(payment_id, invoice_id, _date(payment_date), _money(amount))

    customers = _load_table(
        folder / "customers.csv", ("customer_id", "name"), customer, rejected
    )
    invoices = _load_table(
        folder / "invoices.csv",
        ("invoice_id", "customer_id", "invoice_date", "amount"),
        invoice,
        rejected,
    )
    payments = _load_table(
        folder / "payments.csv",
        ("payment_id", "invoice_id", "payment_date", "amount"),
        payment,
        rejected,
    )
    return Snapshot(customers, invoices, payments, tuple(rejected))


def _load_table(
    path: Path,
    header: tuple[str, ...],
    map_record: Callable[[list[str], Decimal | None], Record],
    rejected: list[Rejected],
) -> dict[str, Accepted[Record]]:
    rows = _read_rows(path, header)
    occurrences = Counter(cells[0] for _, cells in rows if cells and cells[0])
    accepted: dict[str, Accepted[Record]] = {}
    has_amount = header[-1] == "amount"
    for line, cells in rows:
        amount_text = cells[-1] if has_amount and len(cells) == len(header) else None
        amount = _decimal(amount_text)
        try:
            if len(cells) != len(header):
                raise ValueError(f"expected {len(header)} columns, found {len(cells)}")
            record_id = cells[0]
            if not record_id or not record_id.isprintable():
                raise ValueError(f"{header[0]} must be nonempty printable text")
            if occurrences[record_id] > 1:
                raise ValueError(f"duplicate {header[0]} {record_id}")
            accepted[record_id] = Accepted(line, map_record(cells, amount))
        except ValueError as error:
            rejected.append(Rejected(path.name, line, str(error), amount, amount_text))
    return accepted


def _read_rows(path: Path, header: tuple[str, ...]) -> list[tuple[int, list[str]]]:
    line = 1
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, strict=True)
            if tuple(next(reader, ())) != header:
                raise InputError(f"{path.name}:1: expected header {','.join(header)}")
            rows = []
            while True:
                line = reader.line_num + 1
                cells = next(reader, None)
                if cells is None:
                    return rows
                rows.append((line, [cell.strip() for cell in cells]))
    except csv.Error as error:
        raise InputError(f"{path.name}:{line}: invalid CSV: {error}") from error
    except (OSError, UnicodeError) as error:
        raise InputError(f"{path.name}: could not read UTF-8 input: {error}") from error


def _date(value: str) -> date:
    if DATE_PATTERN.fullmatch(value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise ValueError(f"date {value!r} must be a valid date in YYYY-MM-DD format")


def _decimal(value: str | None) -> Decimal | None:
    if value and AMOUNT_PATTERN.fullmatch(value):
        return Decimal(value)
    return None


def _money(amount: Decimal | None) -> Decimal:
    if amount is None:
        raise ValueError("amount must be a plain decimal")
    if amount.copy_abs() >= AMOUNT_LIMIT:
        raise ValueError("amount is outside the NUMERIC(14,2) range")
    cents = amount.quantize(CENT)
    if amount != cents:
        raise ValueError("amount has a fraction smaller than one cent")
    return cents.copy_abs() if cents.is_zero() else cents


def sum_amounts(amounts: Iterable[Decimal]) -> Decimal:
    values = tuple(amounts)
    if not values:
        return ZERO
    integer_digits = max(1, max(amount.adjusted() + 1 for amount in values))
    fractional_digits = max(2, max(-amount.as_tuple().exponent for amount in values))
    # Rejected amounts can exceed the target's precision. Keep their subtotal exact.
    with localcontext() as context:
        context.prec = integer_digits + fractional_digits + len(str(len(values)))
        total = sum(values, ZERO)
    return total
