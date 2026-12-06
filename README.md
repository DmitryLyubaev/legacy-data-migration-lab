# Legacy Data Migration Lab

Move linked CSV records into PostgreSQL and reconcile what each customer owes. The three included CSVs are synthetic. Python handles validation and source totals. PostgreSQL stores the accepted rows and independently aggregates the destination for comparison.

## One-minute demo

From the checkout, run these commands with Docker Compose. The first build downloads the images and Python dependencies.

```sh
docker compose build lab
docker compose up -d --wait db
docker compose run --rm -T lab demo
```

Once PostgreSQL is ready, the demo validates 19 source rows, imports 10 accepted rows, and reports 9 rejects. A second import inserts zero rows. Reconciliation passes, then flags customer `C001` when a deliberate payment change moves the destination balance from `75.00` to `74.00`. The demo rolls back that change and removes its disposable schema.

### Demo output

<details>
<summary>Show the full CLI transcript</summary>

```text
1. Dry run
Would import
  customers.csv:2  C001
  customers.csv:3  C002
  customers.csv:4  C003
  invoices.csv:2  I001
  invoices.csv:3  I002
  invoices.csv:4  I003
  payments.csv:2  P001
  payments.csv:3  P002
  payments.csv:4  P003
  payments.csv:5  P004
19 source rows: 10 accepted, 9 rejected
Rejected rows
  customers.csv:5  duplicate customer_id C-DUP
  customers.csv:6  duplicate customer_id C-DUP
  invoices.csv:5  date '03/04/2024' must be a valid date in YYYY-MM-DD format [amount 90.00]
  invoices.csv:6  missing or rejected customer 'C-DUP' [amount 10.00]
  payments.csv:6  missing or rejected invoice 'I-MISSING' [amount 10.00]
  payments.csv:7  missing or rejected invoice 'I-BAD-DATE' [amount 5.00]
  payments.csv:8  amount must be a plain decimal [unparseable amount 'oops']
  payments.csv:9  amount has a fraction smaller than one cent [amount 5.125]
  payments.csv:10  amount is outside the NUMERIC(14,2) range [amount 1000000000000.00]
  invoices.csv rejected amounts: 100.00 parseable, 0 unavailable or invalid
  payments.csv rejected amounts: 1000000000020.125 parseable, 1 unavailable or invalid
Dry run left destination tables untouched.

2. Import
Import: 10 inserted, 0 already present
  customers: 3 inserted, 0 already present
  invoices: 3 inserted, 0 already present
  payments: 4 inserted, 0 already present
19 source rows: 10 accepted, 9 rejected

3. Repeat import
Import: 0 inserted, 10 already present
  customers: 0 inserted, 3 already present
  invoices: 0 inserted, 3 already present
  payments: 0 inserted, 4 already present
19 source rows: 10 accepted, 9 rejected

4. Reconcile
Reconciliation: PASS
Records    Source  Target
customers       3       3
invoices        3       3
payments        4       4

Per customer (accepted source / PostgreSQL)
Customer  Invoices  Payments         Invoiced           Paid    Outstanding  Status
C001         1 / 1     1 / 1  100.00 / 100.00  25.00 / 25.00  75.00 / 75.00      OK
C002         2 / 2     3 / 3  100.00 / 100.00  45.00 / 45.00  55.00 / 55.00      OK
C003         0 / 0     0 / 0      0.00 / 0.00    0.00 / 0.00    0.00 / 0.00      OK
19 source rows: 10 accepted, 9 rejected
Rejected rows
  customers.csv:5  duplicate customer_id C-DUP
  customers.csv:6  duplicate customer_id C-DUP
  invoices.csv:5  date '03/04/2024' must be a valid date in YYYY-MM-DD format [amount 90.00]
  invoices.csv:6  missing or rejected customer 'C-DUP' [amount 10.00]
  payments.csv:6  missing or rejected invoice 'I-MISSING' [amount 10.00]
  payments.csv:7  missing or rejected invoice 'I-BAD-DATE' [amount 5.00]
  payments.csv:8  amount must be a plain decimal [unparseable amount 'oops']
  payments.csv:9  amount has a fraction smaller than one cent [amount 5.125]
  payments.csv:10  amount is outside the NUMERIC(14,2) range [amount 1000000000000.00]
  invoices.csv rejected amounts: 100.00 parseable, 0 unavailable or invalid
  payments.csv rejected amounts: 1000000000020.125 parseable, 1 unavailable or invalid

5. Deliberately change the C001 payment from 25.00 to 26.00
Reconciliation: MISMATCH
Records    Source  Target
customers       3       3
invoices        3       3
payments        4       4

Per customer (accepted source / PostgreSQL)
Customer  Invoices  Payments         Invoiced           Paid    Outstanding    Status
C001         1 / 1     1 / 1  100.00 / 100.00  25.00 / 26.00  75.00 / 74.00  MISMATCH
C002         2 / 2     3 / 3  100.00 / 100.00  45.00 / 45.00  55.00 / 55.00        OK
C003         0 / 0     0 / 0      0.00 / 0.00    0.00 / 0.00    0.00 / 0.00        OK
19 source rows: 10 accepted, 9 rejected
Rejected rows
  customers.csv:5  duplicate customer_id C-DUP
  customers.csv:6  duplicate customer_id C-DUP
  invoices.csv:5  date '03/04/2024' must be a valid date in YYYY-MM-DD format [amount 90.00]
  invoices.csv:6  missing or rejected customer 'C-DUP' [amount 10.00]
  payments.csv:6  missing or rejected invoice 'I-MISSING' [amount 10.00]
  payments.csv:7  missing or rejected invoice 'I-BAD-DATE' [amount 5.00]
  payments.csv:8  amount must be a plain decimal [unparseable amount 'oops']
  payments.csv:9  amount has a fraction smaller than one cent [amount 5.125]
  payments.csv:10  amount is outside the NUMERIC(14,2) range [amount 1000000000000.00]
  invoices.csv rejected amounts: 100.00 parseable, 0 unavailable or invalid
  payments.csv rejected amounts: 1000000000020.125 parseable, 1 unavailable or invalid
Deliberate change rolled back.
```

</details>

## Run individual commands

```sh
docker compose run --rm -T lab dry-run fixtures
docker compose run --rm -T lab import fixtures
docker compose run --rm -T lab reconcile fixtures
docker compose run --rm -T --entrypoint python lab -m pytest -q
```

Dry run works with PostgreSQL stopped. Start the `db` service first for the other commands and the integration tests. It listens on the Compose network. The ordinary import writes to the persistent Compose volume. `docker compose down` stops the services and keeps this data. For tests with a local Python environment, install `requirements.txt` and run `python -m pytest -q`. Set `DATABASE_URL` for PostgreSQL integration tests, or use the Compose command above. The demo and integration tests create their own schemas and require a database role with that permission.

## Source format and rules

Use UTF-8 CSV files with these headers in order. A UTF-8 BOM is accepted. Fields are trimmed and line endings inside quoted names are normalized. IDs are case-sensitive.

| File | Columns |
| --- | --- |
| `customers.csv` | `customer_id,name` |
| `invoices.csv` | `invoice_id,customer_id,invoice_date,amount` |
| `payments.csv` | `payment_id,invoice_id,payment_date,amount` |

- Dates must be valid calendar dates in `YYYY-MM-DD` form. Amounts use a plain signed decimal in one currency, with no rounding. The importer rejects values that cannot fit exactly in `NUMERIC(14,2)`. Python uses `Decimal`. An outstanding balance below zero represents a credit.
- Every occurrence of a duplicate ID in a file is rejected. A child must refer to an accepted parent in the same snapshot. Rejects show the filename, starting line of the record, and reason. A financial row with the wrong number of fields has an unavailable amount. An unreadable file, invalid header, or broken CSV quoting stops the command before import.
- PostgreSQL uses the legacy IDs as primary keys and enforces the parent links with foreign keys. One transaction inserts customers, then invoices, then payments. An existing ID with matching normalized values is counted as already present. Different values for an existing ID roll back the whole import.
- Reconciliation compares one accepted snapshot with the whole destination. It reports record counts and per-customer invoice and payment counts, invoice totals, payment totals, and outstanding balances. It includes customers with zero activity and flags missing or extra customers. It also lists rejected rows, parseable rejected amount subtotals, and missing or unparseable amounts.
- Reconciliation verifies aggregates. Offset changes within a customer can leave those aggregates unchanged. Use the import replay to check the normalized values of existing source IDs.

Dry run and import return exit code `0` when they complete, even if some rows are rejected. Reconciliation returns `0` for a match and `1` for a mismatch. Input, database, and import-conflict errors return `2`.
