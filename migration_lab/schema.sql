CREATE TABLE customers (
    customer_id text PRIMARY KEY,
    name text NOT NULL
);

CREATE TABLE invoices (
    invoice_id text PRIMARY KEY,
    customer_id text NOT NULL REFERENCES customers (customer_id),
    invoice_date date NOT NULL,
    amount numeric(14, 2) NOT NULL CHECK (amount <> 'NaN'::numeric)
);

CREATE TABLE payments (
    payment_id text PRIMARY KEY,
    invoice_id text NOT NULL REFERENCES invoices (invoice_id),
    payment_date date NOT NULL,
    amount numeric(14, 2) NOT NULL CHECK (amount <> 'NaN'::numeric)
);
