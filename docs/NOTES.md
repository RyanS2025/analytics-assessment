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
- Reach: this is wider than those two customers. **699 of 13,674 customer-months (5.1%)** have net revenue ≤ 0 after rounding to 2 decimals. 666 are negative (only cancellations or returns that month) and 33 are exactly zero. None of them count as active. (Corrected in Block 2: the earlier 690/670/20 used unrounded sums.)
- The same definition applies on both sides of retention: the month M−1 base and the month M repeat buyers.
- Net revenue is **rounded to 2 decimals before the `> 0` test**. Ten customer-months net to float leftovers like 1.4e-13 rather than 0, and unrounded sums can even flip sign depending on summation order (pandas and DuckDB gave slightly different counts).

## Block 2: DuckDB warehouse → `retail.duckdb`
- `build_warehouse()` in `pipeline.py` rebuilds `fact_sales`, `dim_product`, and `dim_customer` from the parquet on every run (`CREATE OR REPLACE`). The table SQL lives in `pipeline.py`; the KPI views will go in `metrics_definitions.sql`.
- New cleaning rule: StockCode uppercased (1,974 rows, 117 codes), e.g. `85123a` → `85123A`, which has the same description. It runs after the drop rules so Block 1's duplicate count stays the same. It leaves 2 rows as exact duplicates; they're kept.
- `dim_product`: most frequent description per code, ties alphabetical. 3,827 codes (3,937 before merging case variants). It includes non-product codes (POST etc.) so every fact row joins.
- `dim_customer`: 4,371 customers. Country is the most frequent (8 customers have 2 countries); `fact_sales.country` keeps the per-sale value.
- `first_purchase_month` = first month with net revenue > 0, which is the same rule as "active". **44 customers have NULL** (e.g. 12346, whose only order was cancelled). They stay in the table so their fact rows still join.
- 6 checks fail the run if broken: fact rows and revenue match the parquet, keys are unique in both dims, and no fact row is missing from either dim.
- `retail.duckdb` is 8 MB and the parquet is 4.2 MB. Whether to commit them is still the deploy block's decision.

## Block 3: KPI views → `metrics_definitions.sql` + `metrics_documentation.md`
- 6 views: the helper `customer_monthly` (the one place the "active" rule lives) plus one view per KPI. `pipeline.py` runs the SQL file after building the tables, so the views rebuild on every run.
- Views don't use `ORDER BY`; whoever reads them (the dashboard) sorts.
- Retention joins M−1 → M by calendar (`+ INTERVAL 1 MONTH`), not `LAG()`, so skipping a month breaks retention.
- AOV keeps the 186 product-less invoices as orders, so it shares KPI 1's numerator. Overall AOV = sum(net) / sum(orders) works because no invoice spans two months.
- `is_partial_month` = the last month in the extract. Dec 2010 ends Dec 23 but is complete, so a "last invoice before month end" rule would be wrong.
- 4 new checks (10 in total): three revenue views add back up to `fact_sales` within £1 (actual drift is under 1p), and `dim_customer.first_purchase_month` agrees with `customer_monthly`.
- `net_quantity` is cast to BIGINT. DuckDB's `sum()` returns HUGEINT, which pandas reads as float.
- Headline values: net £9.74M, overall AOV £487.85, retention 30.8–45.5% in full months (Dec 2011 partial: 22.2%), revenue per customer mean £1,894 / median £644.

## Block 4: Dashboard → `dashboard.py`
- 3 new dashboard views at month × country grain (`sales_by_month_country`, `retention_by_month_country`, `product_sales_by_month_country`), plus a `country` column on `customer_monthly`. All four share `invoice_month` and `country`, so the dashboard filters them with one `WHERE` clause using `?` parameters.
- 3 new checks (13 in total): each dashboard view adds back up to its KPI view, month by month for revenue and retention, and per product. With no filters, the dashboard numbers equal the KPI views.
- Retention tile = pooled Σ retained ÷ Σ base over full months (39.1% for the whole window). It shows "—" and a note when the base is under 30. The chart hides months with a base under 30, and shows a note instead of an empty chart when every month is hidden (e.g. Belgium).
- Revenue per customer under a date filter is "within the selected months", not lifetime. The tile's caption says so.
- Fixed: `retail.duckdb` had grown to 16 MB because `CREATE OR REPLACE` doesn't shrink the file. The pipeline now deletes the file before rebuilding, so it's 8 MB.
- `data/processed/` is gitignored; `retail.duckdb` gets committed (decision 22).
- Deploy check: Community Cloud supports Python 3.14, and every pin has a 3.14 Linux wheel (duckdb 2.0.1 is one `abi3` wheel for 3.12+). Use 3.14 to match local.
- Tested headlessly with Streamlit `AppTest`: defaults, France, Belgium, Dec 2010 only, Dec 2011 only, Sep–Nov 2011. No exceptions, and the notes appear where expected. Also checked visually in light and dark mode.
- Colours: one blue (`#257de0`) for every series, grey (`#9c9c9c`) for the partial month. The grey bar and point are labelled "Partial" directly, plus a caption, instead of a legend.
- Polish (layout only; no logic or numbers changed):
  - Compact tile values (£9.74M, £164k).
  - Chart titles are Streamlit text, which wraps; Plotly titles got clipped.
  - Month labels read "Jan '11" at −45°.
  - Units moved into the tick labels (£, %, `~s` → £150k).
  - The country table's height fits its rows.
  - The insight uses EIRE's country total (£263k).
  - Checked at 1280px with all 6 headless scenarios: every value matches the earlier run.

## Block 5: Deploy → https://ryan-retail-kpis.streamlit.app/
- Deployed from `main` (GitHub `RyanS2025/analytics-assessment`) to Streamlit Community Cloud, with `dashboard.py` as the entry point. `retail.duckdb` is committed (decision 22); `data/raw/` and `data/processed/` are not in the repo.
- Checked the live app at 1280px: the tiles match local (£9.74M, 39.1%, £487.85, £1,894 mean / £644 median, £164k), and the insight shows the final wording.
- The first load after the app has been idle took about 40s (Community Cloud wakes a sleeping app). The browser console errors are platform noise (analytics and an anonymous user-details 404), not app errors.
- Community Cloud redeploys on every push to `main`. If an SQL change is pushed without a rebuilt `retail.duckdb`, the live app goes stale, so the README's refresh steps matter.

## Block 6: README, review, unit tests
- README written for reviewers. Ryan's "Approach" and "Priorities" sections are kept word for word, for him to finish.
- Number audit: recomputed 82 data claims in README.md, docs/, and metrics_documentation.md from the raw file and `retail.duckdb`. Found 2 real mismatches, both now fixed:
  - 220 → 215 codes with several descriptions: 220 was counted before the uppercase rule merged case variants.
  - The ai_usage "off-by-2" line: the gap is 7 (2 "A" rows + 5 duplicates).
  - Also dropped "B" from decision #7's list: it only appears on the dropped "A" invoices.
- Three new known caveats from the mock-interview review (documented only, no code changes):
  - Cancellations land in the month they happen, with no link back to the original invoice.
  - Missing-CustomerID share varies 8.7%–26% of revenue by month.
  - A purchase plus a bigger return in the same month counts as inactive: 79 customer-months, 78 customers (added to decision #13).
- `reconcile()` and the 13 warehouse checks now raise `ValueError` instead of `assert`, which `python -O` would skip. Confirmed by running `python -O pipeline.py`: all 13 checks ran and passed.
- 4 pytest unit tests (`tests/test_pipeline.py`) run the real `clean()` → `build_warehouse()` → views on tiny made-up data with known answers: consecutive-month retention, fully cancelled month not active (including the 5.6e-17 float trap), and reconciliation catching a dropped row and changed money.
- Mutation check: removing the rounding, or letting retention match any later month, makes the matching test fail.
- pytest lives in `requirements-dev.txt`, so the deployed app's `requirements.txt` stays unchanged.

## Block 7: Final requirements check
- `metrics_documentation.md`: added "Refresh frequency / latency" as a shared rule, plus one line for each of the 5 KPIs.
  - Now: on demand (static data). In production: a daily overnight batch, so KPIs are at most about 1 day old.
  - KPI-specific notes: the current month is partial until it closes; closed months don't move, because cancellations count in the month they happen; retention for month M is only final once M closes; revenue per customer is a running total.
- README time table now has Planned vs Actual. The original plan was explore 30 + pipeline 60 (blocks 1–2), metrics 45, dashboard 45, README 30, for 210 minutes. Deploy and setup weren't in the plan.
- `dashboard.pdf`: 2 pages of screenshots from the live app (unfiltered, and filtered to Germany), as a backup in case the app is asleep. Mentioned in `dashboard_link.txt` and the README repo map.

## Block 8: README polish for GitHub
- Layout only; no facts or numbers changed. Approach and Priorities were diffed against the last commit: identical.
- Added:
  - shields.io badges (Python, DuckDB, Streamlit, tests)
  - a TIP callout with the live link
  - the dashboard screenshot (`docs/img/dashboard.png`, the same capture as page 1 of `dashboard.pdf`, pulled from the PDF)
  - a headline-numbers table
  - a table of contents
  - NOTE / WARNING / IMPORTANT / WARNING callouts (net revenue, partial Dec 2011, reconciliation, refresh rule)
- Replaced the ASCII diagram with a Mermaid flowchart. Each stage has its own `classDef` colour, and the reconcile step and the 13 checks are red hexagons placed where they run.
- Views table and repo map moved into `<details>` blocks.
- The "tests passing" badge is static: it's not backed by CI (CI is next step #1). Relabelled "tests: passing locally" before committing.
- After the push, checked the live GitHub render: 4 badges, 5 callouts, the screenshot and the Mermaid diagram (9 nodes, all 5 colours, 0 syntax errors) all render, and none of the 33 internal links are broken.

## Block 9: Repo tidy-up
- Moved `NOTES.md` and `TIMELOG.md` → `docs/`, and `scratch.py` → `scripts/verify_counts.py` (with a 2-line header). Used `git mv`, so file history follows the move.
- `.gitignore` now covers `data/`, `.venv/`, `__pycache__/`, `.mypy_cache/`, `.pytest_cache/`, `.DS_Store` and `.remember/`. None of them was tracked.
- Added `docs/README.md`, an index of the docs folder.
- Ran `ruff format` on all 4 `.py` files. **Proof it changed no code:** each file's syntax tree (AST) is identical before and after. The only manual edits were 3 trailing comments moved onto their own line, because ruff had wrapped those lines awkwardly.
- Updated every reference to the moved files (README repo map, time section and one path in Approach; CLAUDE.md; ai_usage.md; this file). A grep finds no old paths, and every relative Markdown link resolves.
- README: added a blank line in the TIP callout so its two sentences don't run together; shortened the Mermaid labels so the diagram is more compact (same 9 nodes, colours and check points).
- `python pipeline.py` passes all 13 checks and `pytest` passes 4 tests. The rebuild touched `retail.duckdb`, so the committed copy was restored.

## My own checks (done by hand in scripts/verify_counts.py, not by Claude)
- Raw counts: 541,909 rows; 135,080 missing CustomerID (24.9%); 9,288 cancellation lines; 5,268 duplicates; 2,517 price <= 0.
- Price <= 0 check: raw 2,517 vs pipeline 2,510, because 2 "A" rows and 5 duplicates are removed in earlier steps. Counts reconcile.
- Found the Description mixed-type error myself when saving to parquet.
- Looked at extreme quantities myself and found the cancelled bulk orders that led to the "active = net > 0" rule.
- Verified 85123A/85123a = same product before approving uppercasing. Same code also has junk descriptions ("?", "wrongly marked carton"), which supports using the most frequent description.
- Hand-computed Feb 2011 retention in pandas: 35.05% (258 of 736). Matches kpi_monthly_retention exactly.