"""Load the raw UCI Online Retail file, apply cleaning rules, write a clean parquet.

Every rule prints how many rows (and how much revenue) it touches, and the
script fails if rows or revenue don't reconcile at the end.

Run: python pipeline.py
"""
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).parent
RAW_PATH = ROOT / "data/raw/Online Retail.xlsx"
CLEAN_PATH = ROOT / "data/processed/sales_clean.parquet"

# Real product codes: 5 digits + optional letters (e.g. 85123A), or DCGS* (web/eBay items).
# Everything else (POST, DOT, M, D, BANK CHARGES, gift vouchers, ...) is non-product.
PRODUCT_CODE_PATTERN = r"\d{5}[A-Za-z]*|DCGS.*"


def revenue(df):
    """Quantity * UnitPrice summed over the given rows (raw column names)."""
    return (df["Quantity"] * df["UnitPrice"]).sum()


def load_raw(path):
    # Excel stores some IDs/descriptions as numbers; force strings so each column has one type.
    df = pd.read_excel(path, dtype={"InvoiceNo": str, "StockCode": str, "Description": str})
    print(f"Loaded {len(df):,} rows, revenue {revenue(df):,.2f}")
    return df


def drop_rows(df, mask, rule, log):
    """Drop rows where mask is True. Record how many rows and how much revenue were removed."""
    removed = df[mask]
    log.append({"rule": rule, "rows": len(removed), "revenue": revenue(removed)})
    print(f"[drop] {rule}: {len(removed):,} rows, revenue {revenue(removed):,.2f}")
    return df[~mask]


def clean(raw):
    log = []

    # Rule 1: exact duplicate rows. Keep the first copy, drop the rest.
    df = drop_rows(raw, raw.duplicated(), "exact duplicate rows", log)

    # Rule 2: "A" invoices are bad-debt adjustments, not sales.
    df = drop_rows(df, df["InvoiceNo"].str.startswith("A"), "'A' adjustment invoices", log)

    # Rule 3: UnitPrice <= 0 (free items, stock write-offs). This also catches the
    # negative-quantity rows that are not cancellations (damaged/lost stock).
    bad_price = df["UnitPrice"] <= 0
    neg_qty_not_cancel = (df["Quantity"] < 0) & ~df["InvoiceNo"].str.startswith("C")
    overlap = (bad_price & neg_qty_not_cancel).sum()
    df = drop_rows(df, bad_price, "UnitPrice <= 0", log)
    print(f"       includes {overlap:,} negative-qty rows that are not cancellations")

    # Fix types: CustomerID loads as float (17850.0). Int64 is a nullable integer;
    # the cast raises an error if any ID isn't a whole number.
    df["CustomerID"] = df["CustomerID"].astype("Int64")
    # Make sure InvoiceDate is a real datetime before deriving the month (raises if not parseable).
    df["InvoiceDate"] = pd.to_datetime(df["InvoiceDate"])

    # Flag (keep) cancellations. Revenue is NET, so these stay in as negative lines.
    df["is_cancellation"] = df["InvoiceNo"].str.startswith("C")
    cancels = df[df["is_cancellation"]]
    print(f"[flag] cancellations: {len(cancels):,} rows, revenue {revenue(cancels):,.2f}")
    leftover = ((df["Quantity"] < 0) & ~df["is_cancellation"]).sum()
    print(f"[check] negative-qty rows outside cancellations: {leftover}")

    # Flag (keep) non-product lines. They count toward revenue, not toward Top Products.
    df["is_product"] = df["StockCode"].str.fullmatch(PRODUCT_CODE_PATTERN)
    non_product = df[~df["is_product"]]
    print(f"[flag] non-product lines: {len(non_product):,} rows, revenue {revenue(non_product):,.2f}")
    print(f"       codes: {non_product['StockCode'].value_counts().to_dict()}")

    # Keep rows with no CustomerID: real revenue, but excluded later from per-customer KPIs.
    missing = df["CustomerID"].isna()
    print(f"[keep] missing CustomerID: {missing.sum():,} rows ({missing.mean():.1%}), "
          f"revenue {revenue(df[missing]):,.2f}")

    # Derived columns.
    df["invoice_month"] = df["InvoiceDate"].dt.to_period("M").dt.to_timestamp()
    df["line_revenue"] = df["Quantity"] * df["UnitPrice"]
    print(f"[note] last invoice: {df['InvoiceDate'].max()} -> Dec 2011 is a partial month")

    df = df.rename(columns={
        "InvoiceNo": "invoice_no",
        "StockCode": "stock_code",
        "Description": "description",
        "Quantity": "quantity",
        "InvoiceDate": "invoice_ts",
        "UnitPrice": "unit_price",
        "CustomerID": "customer_id",
        "Country": "country",
    })
    columns = [
        "invoice_no", "stock_code", "description", "customer_id", "country",
        "invoice_ts", "invoice_month", "quantity", "unit_price", "line_revenue",
        "is_cancellation", "is_product",
    ]
    return df[columns].reset_index(drop=True), log


def reconcile(raw, clean_df, log):
    """Fail loudly if any rows or revenue went missing outside the logged rules."""
    dropped_rows = sum(entry["rows"] for entry in log)
    dropped_revenue = sum(entry["revenue"] for entry in log)
    raw_revenue = revenue(raw)
    clean_revenue = clean_df["line_revenue"].sum()

    assert len(raw) - dropped_rows == len(clean_df), "row counts don't reconcile"
    assert round(raw_revenue - dropped_revenue, 2) == round(clean_revenue, 2), "revenue doesn't reconcile"

    print(f"[ok] rows: {len(raw):,} raw - {dropped_rows:,} dropped = {len(clean_df):,}")
    print(f"[ok] revenue: {raw_revenue:,.2f} raw - {dropped_revenue:,.2f} dropped = {clean_revenue:,.2f}")


def main():
    raw = load_raw(RAW_PATH)
    clean_df, log = clean(raw)
    reconcile(raw, clean_df, log)
    CLEAN_PATH.parent.mkdir(parents=True, exist_ok=True)
    clean_df.to_parquet(CLEAN_PATH, index=False)
    print(f"Wrote {len(clean_df):,} rows to {CLEAN_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
