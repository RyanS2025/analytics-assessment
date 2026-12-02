# AI Usage Log

I used Claude Code to draft code and docs. Below is what it produced
and what I verified, changed, or caught myself.

## Block 1: Explore + cleaning pipeline
- **Claude:** profiled the data, proposed cleaning rules, drafted pipeline.py
- **Me:**
  - Verified counts independently with scripts/verify_counts.py; found that price <= 0 is 2,517 in the raw data vs 2,510 in the pipeline, and traced 2 of the 7 to "A" invoices (Claude traced the other 5 to duplicates dropped first)
  - Hit the Description mixed-type error myself and told Claude to read it as string
  - Added to Claude's plan: revenue reconciliation (not just rows), CustomerID as nullable int, InvoiceDate as datetime
  - Looked at extreme quantities and found the cancelled bulk orders; defined active customer as net revenue > 0

## Block 2: Warehouse tables
- **Claude:** found StockCodes differing only by case, proposed uppercasing
- **Me:** verified 85123A/85123a are the same product before approving; also found junk descriptions ("?", "wrongly marked carton") under the same code

## Block 3: KPI views
- **Claude:** wrote the 6 views, metrics docs, and 4 new checks
- **Me:** independently recomputed Feb 2011 retention in pandas (258/736 = 35.05%); matched the view exactly

## Block 4: Dashboard
- **Claude:** built finer views, dashboard.py, ran AppTest scenarios, polished layout
- **Me:** asked up front which KPIs respond to which filter (no silent global numbers); made Claude verify Python 3.14 / duckdb support before building; tested the dashboard in the browser (France and date-range filters) and found truncated tiles, cut-off chart labels, blank table rows, and a wrong figure in the insight (£250k vs table's £263k)
- Claude flagged that £13k of EIRE's £263k has no CustomerID; I worded the insight "almost all from just 3 customers" so it matches both the country table and the per-customer tile

## Docs
- **Claude:** created the empty decisions.md template; flagged 3 numbers that didn't match pipeline output (wrong month, rows% vs revenue%, rule-order count)
- **Me:** wrote the decisions.md entries; rewrote the 3 flagged ones using the pipeline's logged counts