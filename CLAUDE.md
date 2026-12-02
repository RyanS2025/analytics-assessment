# Analytics Engineering Co-op Take-Home (Northeastern)

## Context
- Take-home for an Analytics Engineering co-op. Timebox: 3–4 hours. Incomplete is expected.
- Graded on engineering decisions, prioritization, correctness, and clear trade-offs, not feature count or polish.
- I (Ryan) will do a live technical walkthrough of this code. I must be able to explain every line.

## How to work with me
- Keep it simple (KISS). Prefer plain pandas + SQL over clever abstractions.
- Small steps. Do one block at a time, then stop and explain what you did in 3–5 bullets.
- Before writing code for a block, show me a short plan and wait for my OK.
- Short, plain comments. No over-engineering, no extra frameworks.
- After each block: append decisions/assumptions to `docs/NOTES.md` and remind me to commit.
- Never silently drop data. Every cleaning rule must log how many rows it affected.

## Stack (decided)
- Python 3 + pandas for loading/cleaning
- DuckDB (local file `retail.duckdb`) as the warehouse
- Plain SQL views in `metrics_definitions.sql` (no dbt; deferred, explained in README)
- Streamlit dashboard (`dashboard.py`), deployed to Streamlit Community Cloud for a public link

## Dataset
- UCI Online Retail (UK retailer, Dec 2010–Dec 2011, ~540K rows)
- Columns: InvoiceNo, StockCode, Description, Quantity, InvoiceDate, UnitPrice, CustomerID, Country
- Raw file lives in `data/raw/` (not committed if large). Cache a cleaned parquet after first load.

## Known data issues (each needs an explicit, documented rule)
- InvoiceNo starting with "C" = cancellation (negative Quantity). Revenue = NET (sales minus cancellations).
- ~25% rows missing CustomerID: keep for revenue; exclude from retention and per-customer metrics.
- Non-product StockCodes (POST, DOT, M, D, BANK CHARGES, AMAZONFEE, CRUK, S, etc.): flag as non-product; exclude from Top Products. DCGS* codes are real products (web/eBay items).
- "A" invoices (3 bad-debt adjustment rows): drop all 3. They aren't sales, and the price rule would otherwise drop only the two negative ones, leaving +£11,062 in revenue.
- UnitPrice <= 0: exclude (log count).
- Exact duplicate rows (~5K): drop (log count).
- Dec 2011 is a partial month (ends ~Dec 9): flag it in charts and docs.
- Same StockCode can have several Descriptions: use the most frequent one in dim_product.
- StockCode case variants (85123a vs 85123A) are the same product: uppercase in pipeline.py (after the drop rules).
- Net revenue "> 0" tests (active customer, first_purchase_month) round to 2 decimals first: float leftovers like 1e-13 exist.

## Data model
- `fact_sales` (one row per invoice line): invoice_no, stock_code, customer_id, country, invoice_ts, invoice_month, quantity, unit_price, line_revenue, is_cancellation, is_product
- `dim_product`: stock_code, description
- `dim_customer`: customer_id, country, first_purchase_month

## The 5 KPIs (as views)
1. Monthly net revenue
2. Monthly customer retention = % of customers active in month M-1 who also bought in month M
3. Average order value = net revenue / distinct non-cancelled invoices
4. Observed revenue per customer (CLV proxy, not true CLV)
5. Top products by net revenue

## Deliverables
Repo root: README.md, pipeline.py, metrics_definitions.sql, metrics_documentation.md, requirements.txt, dashboard.py, dashboard_link.txt
docs/: NOTES.md, TIMELOG.md
