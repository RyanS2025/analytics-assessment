# Decisions

## 1. Stack: Python + DuckDB + SQL views + Streamlit
Options: Postgres / BigQuery / DuckDB; dbt vs plain SQL
Choice: DuckDB file, plain SQL views, Streamlit
Why: no server to set up, anyone can run it with pip install. dbt is
better long term but too much setup for a 3–4 hr timebox. Listed as next step.

## 2. Net vs gross revenue
- **Decision:** how to treat cancellations in revenue
- **Options considered:** gross sales only / net of cancellations
- **Choice:** net (cancellations subtract)
- **Why:** the two biggest orders (74,215 units in Jan 2011, 80,995 units in Dec 2011) were cancelled within ~15 min. Gross would inflate those months by ~£245k.

## 3. Missing CustomerID
- **Decision:** what to do with rows that have no customer
- **Options considered:** drop rows / keep for revenue only
- **Choice:** keep for revenue, exclude from retention and per-customer revenue
- **Why:** 132,564 rows after cleaning (24.8% of rows, £1.46M = 15% of revenue). Dropping them would understate revenue by 15%. Can't track a customer we can't identify.

## 4. Drop "A" invoices (3 rows)
Options: flag as non-product / drop
Choice: drop
Why: they're bad-debt adjustments, not sales. Flagging would leave a
+£11,062 in Aug 2011 revenue since the matching negative rows get
removed by the price rule.

## 5. UnitPrice <= 0
- **Decision:** what to do with zero/negative price rows
- **Options considered:** keep / drop
- **Choice:** drop
- **Why:** 2,517 in raw data, 2,510 removed by the pipeline (2 were "A" rows, 5 were duplicates already dropped). Checked the rows: warehouse write-offs ("printing smudges/thrown away") and £0 shipments, not revenue. Caveat: a few were real free shipments (e.g. 12,540 stickers).

## 6. Drop exact duplicates (5,268)
Choice: drop
Why: identical rows down to the minute look like system double-logging.
Assumption, not proven.

## 7. Product vs non-product codes
Options: hardcoded list / pattern rule
Choice: pattern (5 digits + optional letters, or DCGS = product); everything else non-product
Why: unknown codes default to non-product, which is safer for Top Products.
Verified the list myself: POST, DOT, M, C2, D, S, BANK CHARGES,
AMAZONFEE, CRUK, PADS, B, gift vouchers. DCGS are real items, kept.
Non-product rows stay in revenue (e.g. postage, discounts) but not Top Products.

## 8. Active customer = net revenue > 0 in that month
Options: any invoice / net revenue > 0
Choice: net revenue > 0
Why: customer 12346 ordered and cancelled everything the same day.
Shouldn't count as a retained/active customer.

## 9. Data types
Choice: Description read as string, CustomerID as nullable integer,
InvoiceDate as datetime
Why: Description has some numeric values (broke parquet). CustomerID
loaded as float (17850.0), bad for joins.

## 10. Reconcile rows AND revenue
Choice: pipeline asserts raw − dropped = final, for both rows and £
Why: row counts can match while money doesn't.

## Known caveats (not fixed)
- Dec 2011 is partial (data ends Dec 9). Flagged on charts.
- Some cancellations may be for orders before Dec 2010, so early
  months' net revenue may be slightly low.