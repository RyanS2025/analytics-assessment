# Notes

Running log of decisions and assumptions, one section per block.

## Block 0: Repo skeleton + environment
- Local env is Python 3.14.0 in `.venv`. Streamlit Cloud must be set to a matching Python version at deploy time.
- `requirements.txt` pins only the 6 top-level packages to the versions tested locally (`==`). I didn't commit a full `pip freeze` because it's noisy and harder to read.
- pandas is 3.x, where Copy-on-Write and the new string dtype are the defaults. Cleaning code should avoid chained assignment (`df[col][mask] = ...`).
- `.gitignore` excludes `data/raw/` (46 MB of re-downloadable source), `.venv/`, `__pycache__/`, `.DS_Store`, and `.remember/` (local Claude Code plugin state).
- `retail.duckdb` and the cleaned parquet are deliberately not ignored yet. The deployed dashboard needs data in the repo, so this gets decided in the deploy block.

## Block 1: Load + clean → `data/processed/sales_clean.parquet`
- Source is the xlsx (the zip contains the same file). It loads in about 11s, so there's no skip-if-cached logic; the parquet is the hand-off to Block 2.
- InvoiceNo, StockCode, and Description are read as strings. Description has numeric cells, which crashed the parquet write.
- Rules run in order: duplicates → "A" invoices → UnitPrice ≤ 0. Each one logs the rows and revenue it removed, counted at that step, so no row is counted twice.
- Dropped all 3 "A" invoices (12 Aug 2011, bad-debt adjustments). The price rule alone would have kept the +£11,062.06 row.
- `is_product` = 5 digits + optional letters, or `DCGS*` (real web/eBay items). PADS (3 rows at £0.001) ends up non-product, which makes no practical difference.
- Non-product lines net to **−£34,249** (Amazon fees, manual adjustments, and discounts outweigh postage). Per CLAUDE.md they stay in net revenue and are only excluded from Top Products.
- CustomerID is cast to nullable `Int64`. InvoiceDate is forced to datetime before deriving `invoice_month`.
- Reconciliation asserts on **rows and revenue**. Result: 541,909 − 7,781 = 534,128 rows; £9,747,747.93 − £10,678.92 = £9,737,069.01.
- **Caveat (not fixed):** some cancellations may refer to orders placed before Dec 2010, when the data starts. Those original sales aren't in the data, so net revenue for the earliest months could be slightly understated.
- Largest orders (80,995 and 74,215 units) were cancelled within ~15 min. Net revenue handles it; gross would inflate Dec/Jan by ~£245k.
- Price ≤ 0 rows include warehouse write-offs ("thrown away") and one 12,540-unit £0 shipment. Removed: not revenue.

## Decision (for Block 3): a customer is "active" in a month only if their net revenue that month is > 0
- Why: customer 12346 (Jan 2011, 74,215 units, £77,183.60) and customer 16446 (Dec 2011, 80,995 units, £168,469.60) each placed a huge order that was cancelled within ~15 min the same day, so each month nets to £0. Counting them as active would treat a cancelled order as a retained customer.
- Reach: this is wider than those two customers. **690 of 13,674 customer-months (5.0%)** have net revenue ≤ 0. 670 are negative (only cancellations or returns that month) and 20 are exactly zero. None of them count as active.
- The same definition applies on both sides of retention: the month M−1 base and the month M repeat buyers.
