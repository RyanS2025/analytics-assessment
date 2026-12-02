"""Load the raw UCI Online Retail file, clean it, and build the DuckDB warehouse.

1. Clean with pandas -> data/processed/sales_clean.parquet
2. Build fact_sales, dim_product, dim_customer in retail.duckdb from that parquet
3. Create the KPI views from metrics_definitions.sql

Every rule prints how many rows (and how much revenue) it touches, and the
script fails if rows, revenue, or table keys don't check out.

Run: python pipeline.py
"""

from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).parent
RAW_PATH = ROOT / "data/raw/Online Retail.xlsx"
CLEAN_PATH = ROOT / "data/processed/sales_clean.parquet"
DB_PATH = ROOT / "retail.duckdb"
METRICS_SQL_PATH = ROOT / "metrics_definitions.sql"

# Real product codes: 5 digits + optional letters (e.g. 85123A), or DCGS* (web/eBay items).
# Everything else (POST, DOT, M, D, BANK CHARGES, gift vouchers, ...) is non-product.
PRODUCT_CODE_PATTERN = r"\d{5}[A-Za-z]*|DCGS.*"


def revenue(df):
    """Quantity * UnitPrice summed over the given rows (raw column names)."""
    return (df["Quantity"] * df["UnitPrice"]).sum()


def load_raw(path):
    # Excel stores some IDs/descriptions as numbers; force strings so each column has one type.
    df = pd.read_excel(
        path, dtype={"InvoiceNo": str, "StockCode": str, "Description": str}
    )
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
    df = drop_rows(
        df, df["InvoiceNo"].str.startswith("A"), "'A' adjustment invoices", log
    )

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

    # Fix StockCode case: "85123a" and "85123A" are the same product. Done after the
    # drop rules so it can't create new "exact duplicates" and change their counts.
    upper_code = df["StockCode"].str.upper()
    print(
        f"[fix] lowercase StockCode -> uppercase: {(df['StockCode'] != upper_code).sum():,} rows"
    )
    df["StockCode"] = upper_code

    # Flag (keep) cancellations. Revenue is NET, so these stay in as negative lines.
    df["is_cancellation"] = df["InvoiceNo"].str.startswith("C")
    cancels = df[df["is_cancellation"]]
    print(
        f"[flag] cancellations: {len(cancels):,} rows, revenue {revenue(cancels):,.2f}"
    )
    leftover = ((df["Quantity"] < 0) & ~df["is_cancellation"]).sum()
    print(f"[check] negative-qty rows outside cancellations: {leftover}")

    # Flag (keep) non-product lines. They count toward revenue, not toward Top Products.
    df["is_product"] = df["StockCode"].str.fullmatch(PRODUCT_CODE_PATTERN)
    non_product = df[~df["is_product"]]
    print(
        f"[flag] non-product lines: {len(non_product):,} rows, revenue {revenue(non_product):,.2f}"
    )
    print(f"       codes: {non_product['StockCode'].value_counts().to_dict()}")

    # Keep rows with no CustomerID: real revenue, but excluded later from per-customer KPIs.
    missing = df["CustomerID"].isna()
    print(
        f"[keep] missing CustomerID: {missing.sum():,} rows ({missing.mean():.1%}), "
        f"revenue {revenue(df[missing]):,.2f}"
    )

    # Derived columns.
    df["invoice_month"] = df["InvoiceDate"].dt.to_period("M").dt.to_timestamp()
    df["line_revenue"] = df["Quantity"] * df["UnitPrice"]
    print(
        f"[note] last invoice: {df['InvoiceDate'].max()} -> Dec 2011 is a partial month"
    )

    df = df.rename(
        columns={
            "InvoiceNo": "invoice_no",
            "StockCode": "stock_code",
            "Description": "description",
            "Quantity": "quantity",
            "InvoiceDate": "invoice_ts",
            "UnitPrice": "unit_price",
            "CustomerID": "customer_id",
            "Country": "country",
        }
    )
    columns = [
        "invoice_no",
        "stock_code",
        "description",
        "customer_id",
        "country",
        "invoice_ts",
        "invoice_month",
        "quantity",
        "unit_price",
        "line_revenue",
        "is_cancellation",
        "is_product",
    ]
    return df[columns].reset_index(drop=True), log


def reconcile(raw, clean_df, log):
    """Fail loudly if any rows or revenue went missing outside the logged rules."""
    dropped_rows = sum(entry["rows"] for entry in log)
    dropped_revenue = sum(entry["revenue"] for entry in log)
    raw_revenue = revenue(raw)
    clean_revenue = clean_df["line_revenue"].sum()

    # raise, not assert: `python -O` silently skips asserts, and this check must always run.
    if len(raw) - dropped_rows != len(clean_df):
        raise ValueError(
            f"row counts don't reconcile: {len(raw):,} raw - {dropped_rows:,} dropped "
            f"!= {len(clean_df):,} clean"
        )
    if round(raw_revenue - dropped_revenue, 2) != round(clean_revenue, 2):
        raise ValueError(
            f"revenue doesn't reconcile: {raw_revenue:,.2f} raw - {dropped_revenue:,.2f} "
            f"dropped != {clean_revenue:,.2f} clean"
        )

    print(f"[ok] rows: {len(raw):,} raw - {dropped_rows:,} dropped = {len(clean_df):,}")
    print(
        f"[ok] revenue: {raw_revenue:,.2f} raw - {dropped_revenue:,.2f} dropped = {clean_revenue:,.2f}"
    )


FACT_SALES_SQL = """
CREATE OR REPLACE TABLE fact_sales AS
SELECT invoice_no, stock_code, customer_id, country, invoice_ts,
       CAST(invoice_month AS DATE) AS invoice_month,
       quantity, unit_price, line_revenue, is_cancellation, is_product
FROM stg
"""

# One row per stock_code: its most frequent description.
# Ties (4 codes) are broken alphabetically so every run gives the same answer.
DIM_PRODUCT_SQL = """
CREATE OR REPLACE TABLE dim_product AS
WITH counts AS (
    SELECT stock_code, description, count(*) AS n
    FROM stg
    GROUP BY stock_code, description
),
ranked AS (
    SELECT stock_code, description,
           ROW_NUMBER() OVER (PARTITION BY stock_code ORDER BY n DESC, description) AS rn
    FROM counts
)
SELECT stock_code, description FROM ranked WHERE rn = 1
"""

# One row per known customer: most frequent country (ties alphabetical), and the
# first month their net revenue was > 0 (NULL if never; same rule as "active").
DIM_CUSTOMER_SQL = """
CREATE OR REPLACE TABLE dim_customer AS
WITH country_counts AS (
    SELECT customer_id, country, count(*) AS n
    FROM fact_sales
    WHERE customer_id IS NOT NULL
    GROUP BY customer_id, country
),
main_country AS (
    SELECT customer_id, country,
           ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY n DESC, country) AS rn
    FROM country_counts
),
monthly AS (
    SELECT customer_id, invoice_month, round(sum(line_revenue), 2) AS net_revenue
    FROM fact_sales
    WHERE customer_id IS NOT NULL
    GROUP BY customer_id, invoice_month
),
first_month AS (
    SELECT customer_id,
           min(invoice_month) FILTER (WHERE net_revenue > 0) AS first_purchase_month
    FROM monthly
    GROUP BY customer_id
)
SELECT c.customer_id, c.country, f.first_purchase_month
FROM main_country c
JOIN first_month f ON f.customer_id = c.customer_id
WHERE c.rn = 1
"""

# Each check is a query that must return 0.
WAREHOUSE_CHECKS = {
    "fact_sales row count differs from parquet": "SELECT (SELECT count(*) FROM fact_sales) - (SELECT count(*) FROM stg)",
    "fact_sales revenue differs from parquet": "SELECT round((SELECT sum(line_revenue) FROM fact_sales) - (SELECT sum(line_revenue) FROM stg), 2)",
    "duplicate stock_code in dim_product": "SELECT count(*) - count(DISTINCT stock_code) FROM dim_product",
    "duplicate customer_id in dim_customer": "SELECT count(*) - count(DISTINCT customer_id) FROM dim_customer",
    "fact rows with no dim_product match": """SELECT count(*) FROM fact_sales f
           LEFT JOIN dim_product p ON p.stock_code = f.stock_code
           WHERE p.stock_code IS NULL""",
    "fact rows with no dim_customer match": """SELECT count(*) FROM fact_sales f
           LEFT JOIN dim_customer c ON c.customer_id = f.customer_id
           WHERE f.customer_id IS NOT NULL AND c.customer_id IS NULL""",
    # KPI views round each row to pennies, so their sum can drift from the exact
    # total by a few pence. These return 1 if the gap is more than £1.
    "kpi_monthly_revenue doesn't add up to fact_sales": """SELECT CAST(abs((SELECT sum(net_revenue) FROM kpi_monthly_revenue)
                         - (SELECT sum(line_revenue) FROM fact_sales)) > 1 AS INTEGER)""",
    "kpi_customer_revenue doesn't add up to known-customer revenue": """SELECT CAST(abs((SELECT sum(net_revenue) FROM kpi_customer_revenue)
                         - (SELECT sum(line_revenue) FROM fact_sales WHERE customer_id IS NOT NULL)) > 1 AS INTEGER)""",
    "kpi_top_products doesn't add up to product revenue": """SELECT CAST(abs((SELECT sum(net_revenue) FROM kpi_top_products)
                         - (SELECT sum(line_revenue) FROM fact_sales WHERE is_product)) > 1 AS INTEGER)""",
    # The "active" rule is written twice (dim_customer SQL above, customer_monthly view).
    # This catches the two drifting apart.
    "dim_customer.first_purchase_month disagrees with customer_monthly": """SELECT count(*) FROM dim_customer c
           LEFT JOIN (SELECT customer_id, min(invoice_month) AS first_active
                      FROM customer_monthly WHERE is_active GROUP BY customer_id) a
             ON a.customer_id = c.customer_id
           WHERE c.first_purchase_month IS DISTINCT FROM a.first_active""",
    # Dashboard views (month x country) must add back up to the official KPI views.
    "sales_by_month_country doesn't match kpi_monthly_revenue / kpi_monthly_aov": """SELECT count(*) FROM kpi_monthly_revenue k
           JOIN kpi_monthly_aov a ON a.invoice_month = k.invoice_month
           LEFT JOIN (SELECT invoice_month, sum(net_revenue) AS net, sum(orders) AS orders
                      FROM sales_by_month_country GROUP BY invoice_month) s
             ON s.invoice_month = k.invoice_month
           WHERE s.invoice_month IS NULL OR abs(s.net - k.net_revenue) > 1 OR s.orders <> a.orders""",
    "retention_by_month_country doesn't match kpi_monthly_retention": """SELECT count(*) FROM kpi_monthly_retention k
           LEFT JOIN (SELECT invoice_month, sum(customers_prev_month) AS prev,
                             sum(customers_retained) AS kept
                      FROM retention_by_month_country GROUP BY invoice_month) r
             ON r.invoice_month = k.invoice_month
           WHERE r.invoice_month IS NULL OR r.prev <> k.customers_prev_month
              OR r.kept <> k.customers_retained""",
    "product_sales_by_month_country doesn't match kpi_top_products": """SELECT count(*) FROM kpi_top_products k
           LEFT JOIN (SELECT stock_code, sum(net_revenue) AS net, sum(orders) AS orders
                      FROM product_sales_by_month_country GROUP BY stock_code) g
             ON g.stock_code = k.stock_code
           WHERE g.stock_code IS NULL OR abs(g.net - k.net_revenue) > 1 OR g.orders <> k.orders""",
}


def build_warehouse(parquet_path, db_path):
    """Rebuild the warehouse tables and KPI views from the clean parquet, then run checks."""
    # Start from a fresh file: CREATE OR REPLACE doesn't shrink it, so it grew on every run.
    db_path.unlink(missing_ok=True)
    with duckdb.connect(str(db_path)) as con:
        # Temp staging table: lives only for this connection, not saved in the file.
        con.execute(
            f"CREATE TEMP TABLE stg AS SELECT * FROM read_parquet('{parquet_path}')"
        )
        con.execute(FACT_SALES_SQL)
        con.execute(DIM_PRODUCT_SQL)
        con.execute(DIM_CUSTOMER_SQL)
        con.execute(METRICS_SQL_PATH.read_text())  # all KPI views (several statements)

        for table in ["fact_sales", "dim_product", "dim_customer"]:
            print(
                f"[table] {table}: {con.execute(f'SELECT count(*) FROM {table}').fetchone()[0]:,} rows"
            )
        views = con.execute(
            "SELECT view_name FROM duckdb_views() WHERE NOT internal ORDER BY 1"
        ).fetchall()
        print(f"[views] {', '.join(v[0] for v in views)}")
        no_first = con.execute(
            "SELECT count(*) FROM dim_customer WHERE first_purchase_month IS NULL"
        ).fetchone()[0]
        print(f"[note] customers with no month of net revenue > 0: {no_first}")

        for problem, sql in WAREHOUSE_CHECKS.items():
            result = con.execute(sql).fetchone()[0]
            if result != 0:  # raise, not assert, so `python -O` can't skip it
                raise ValueError(f"warehouse check failed: {problem}: {result}")
        print(f"[ok] {len(WAREHOUSE_CHECKS)} warehouse checks passed")


def main():
    raw = load_raw(RAW_PATH)
    clean_df, log = clean(raw)
    reconcile(raw, clean_df, log)
    CLEAN_PATH.parent.mkdir(parents=True, exist_ok=True)
    clean_df.to_parquet(CLEAN_PATH, index=False)
    print(f"Wrote {len(clean_df):,} rows to {CLEAN_PATH.relative_to(ROOT)}")
    build_warehouse(CLEAN_PATH, DB_PATH)
    print(f"Wrote warehouse to {DB_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
