"""Unit tests on a tiny made-up dataset, with answers you can check by hand.

Each warehouse test runs the real code path: pipeline.clean() -> parquet ->
build_warehouse() (the real SQL in metrics_definitions.sql, plus all 13 checks),
then queries the views.

Run: pytest
"""

import duckdb
import pandas as pd
import pytest

import pipeline


def line(invoice, customer, day, qty, price):
    """One raw invoice line, shaped like a row from the Excel file."""
    return {
        "InvoiceNo": invoice,
        "StockCode": "85123A",
        "Description": "TEST ITEM",
        "Quantity": qty,
        "InvoiceDate": pd.Timestamp(day),
        "UnitPrice": price,
        "CustomerID": float(customer),
        "Country": "United Kingdom",
    }


def build(tmp_path, rows):
    """Run the real pipeline on made-up rows; return a read-only connection to the result."""
    raw = pd.DataFrame(rows)
    clean_df, log = pipeline.clean(raw)
    pipeline.reconcile(raw, clean_df, log)
    parquet_path = tmp_path / "sales.parquet"
    db_path = tmp_path / "test.duckdb"
    clean_df.to_parquet(parquet_path, index=False)
    pipeline.build_warehouse(parquet_path, db_path)
    return duckdb.connect(str(db_path), read_only=True)


def test_retention_needs_consecutive_calendar_months(tmp_path):
    # Customer 1 buys in Jan and Mar (skips Feb). Customer 2 buys in Jan and Feb.
    con = build(
        tmp_path,
        [
            line("1001", 1, "2011-01-10", 1, 5.0),
            line("1002", 2, "2011-01-11", 1, 5.0),
            line("1003", 2, "2011-02-10", 1, 5.0),
            line("1004", 1, "2011-03-10", 1, 5.0),
        ],
    )
    rows = con.execute("""
        SELECT strftime(invoice_month, '%Y-%m'), customers_prev_month, customers_retained
        FROM kpi_monthly_retention ORDER BY invoice_month""").fetchall()
    # Feb: both bought in Jan, only customer 2 came back -> 2 base, 1 retained.
    # Mar: only customer 2 bought in Feb, and didn't come back -> 1 base, 0 retained.
    # Customer 1's March purchase is never "retained", because Feb was skipped
    # (a LAG()-based "previous active month" rule would wrongly count it).
    assert rows == [("2011-02", 2, 1), ("2011-03", 1, 0)]


def test_fully_cancelled_month_is_not_active(tmp_path):
    # Buy 3 x £0.10, then cancel 1 x £0.30 in the same month. In floating point
    # that sums to 5.6e-17, not 0, so this also tests the round-to-pennies rule.
    rows = [
        line("1001", 7, "2011-01-10", 3, 0.10),
        line("C1002", 7, "2011-01-12", -1, 0.30),
    ]
    # The float trap is real: the raw sum is above 0.
    assert sum(r["Quantity"] * r["UnitPrice"] for r in rows) > 0
    con = build(tmp_path, rows)
    is_active = con.execute(
        "SELECT is_active FROM customer_monthly WHERE customer_id = 7"
    ).fetchone()[0]
    first_month = con.execute(
        "SELECT first_purchase_month FROM dim_customer WHERE customer_id = 7"
    ).fetchone()[0]
    assert is_active is False
    assert first_month is None


def test_reconcile_catches_a_dropped_row():
    # The duplicate is a logged drop (rule 1), so the untouched output must still pass.
    raw = pd.DataFrame(
        [
            line("1001", 1, "2011-01-10", 2, 5.0),
            # Exact duplicate of the line above -> dropped and logged.
            line("1001", 1, "2011-01-10", 2, 5.0),
            line("1002", 2, "2011-01-11", 1, 3.0),
        ]
    )
    clean_df, log = pipeline.clean(raw)
    pipeline.reconcile(raw, clean_df, log)  # positive control: no error

    # A row that disappears without being logged must be caught.
    with pytest.raises(ValueError, match="row counts don't reconcile"):
        pipeline.reconcile(raw, clean_df.iloc[1:], log)


def test_reconcile_catches_changed_money_with_same_row_count():
    raw = pd.DataFrame(
        [line("1001", 1, "2011-01-10", 2, 5.0), line("1002", 2, "2011-01-11", 1, 3.0)]
    )
    clean_df, log = pipeline.clean(raw)

    # Same number of rows, but £1 has gone missing: row counts match, money doesn't.
    tampered = clean_df.copy()
    tampered.loc[0, "line_revenue"] -= 1.00
    with pytest.raises(ValueError, match="revenue doesn't reconcile"):
        pipeline.reconcile(raw, tampered, log)
