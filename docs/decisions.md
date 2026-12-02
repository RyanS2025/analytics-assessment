# Decisions

## 1. Stack
- **Decision:** what tools to build with
- **Options considered:** Postgres / BigQuery / DuckDB; dbt vs plain SQL
- **Choice:** DuckDB file + plain SQL views + Streamlit
- **Why:** no server setup, runs with pip install. dbt is better long term but too much setup for a 3–4 hr timebox. Listed as next step.

## 2. Net vs gross revenue
- **Decision:** how to treat cancellations in revenue
- **Options considered:** gross sales only / net of cancellations
- **Choice:** net (cancellations subtract)
- **Why:** the two biggest orders (74,215 units in Jan 2011, 80,995 units in Dec 2011) were cancelled within ~15 min. Gross would inflate those months by ~£245k combined.

## 3. Missing CustomerID
- **Decision:** what to do with rows that have no customer
- **Options considered:** drop rows / keep for revenue only
- **Choice:** keep for revenue, exclude from retention and per-customer revenue
- **Why:** 132,564 rows after cleaning (24.8% of rows, £1.46M = 15% of revenue). Dropping them would understate revenue by 15%. Can't track a customer we can't identify.

## 4. "A" invoices
- **Decision:** how to handle 3 bad-debt adjustment rows
- **Options considered:** flag as non-product / drop
- **Choice:** drop
- **Why:** not sales. Flagging would leave +£11,062 in Aug 2011 revenue, since the matching negative rows get removed by the price rule.

## 5. UnitPrice <= 0
- **Decision:** what to do with zero/negative price rows
- **Options considered:** keep / drop
- **Choice:** drop
- **Why:** 2,517 in raw data, 2,510 removed by the pipeline (2 were "A" rows, 5 were duplicates already dropped). Checked the rows: warehouse write-offs ("printing smudges/thrown away") and £0 shipments, not revenue. Caveat: a few were real free shipments (e.g. 12,540 stickers).

## 6. Exact duplicates
- **Decision:** what to do with 5,268 identical rows
- **Options considered:** keep / drop
- **Choice:** drop
- **Why:** identical down to the minute, looks like double-logging. Assumption, not proven. Would confirm with the source team.

## 7. Product vs non-product codes
- **Decision:** how to tell real products from fees/postage
- **Options considered:** hardcoded list / pattern rule
- **Choice:** pattern: 5 digits + optional letters, or DCGS = product; everything else non-product
- **Why:** unknown codes default to non-product, safer for Top Products. Verified the list myself (POST, DOT, M, C2, D, S, BANK CHARGES, AMAZONFEE, CRUK, PADS, gift vouchers). DCGS are real items. Non-product rows stay in revenue, just not in Top Products. They net to −£34,249 (fees and discounts outweigh postage).

## 8. StockCode case
- **Decision:** codes that differ only by case (85123A vs 85123a)
- **Options considered:** leave as-is / uppercase
- **Choice:** uppercase
- **Why:** 117 codes, 1,974 rows, £31k. Checked 85123A myself: same product and description. Otherwise Top Products splits one item into two. Runs after the drop rules so the duplicate count stays the same; this leaves 2 new exact duplicates, which are kept.

## 9. Data types
- **Decision:** column types on load
- **Options considered:** pandas defaults / explicit types
- **Choice:** Description as string, CustomerID as nullable int, InvoiceDate as datetime
- **Why:** Description has some numeric values (broke parquet). CustomerID loaded as float (17850.0), bad for joins.

## 10. Reconciliation
- **Decision:** how to prove no data goes missing
- **Options considered:** row count check / row + revenue check
- **Choice:** raw − dropped = final for both rows and £, or the pipeline stops with a ValueError (not `assert`, which `python -O` silently skips); KPI views must add back up to fact_sales
- **Why:** row counts can match while the money doesn't. Result: 541,909 − 7,781 = 534,128 rows; £9,747,747.93 − £10,678.92 = £9,737,069.01.

## 11. Product description
- **Decision:** 215 codes have more than one description (after merging case variants)
- **Options considered:** first seen / most frequent
- **Choice:** most frequent, ties broken alphabetically
- **Why:** variants are typos or junk ("?", "wrongly marked carton"). Tie-break makes every run give the same result.

## 12. Customer country
- **Decision:** 8 customers have more than one country
- **Options considered:** first seen / most frequent
- **Choice:** most frequent, ties alphabetical
- **Why:** same idea as descriptions. Country revenue uses the country on each sale, so this only affects per-customer views.

## 13. Active customer
- **Decision:** when a customer counts as active in a month
- **Options considered:** any invoice / net revenue > 0
- **Choice:** net revenue > 0
- **Why:** customer 12346 ordered and cancelled everything the same day. Shouldn't count as active or retained. Affects 699 of 13,674 customer-months (5.1%). Net revenue is rounded to 2 decimals before the > 0 test, because float leftovers like 1.4e-13 would otherwise count as "active."
- **Known edge:** a customer who makes a new purchase but returns more (often from an older order) in the same month nets ≤ 0, so counts as inactive. This happens in 79 customer-months (78 customers).

## 14. First purchase month
- **Decision:** what counts as a customer's first month
- **Options considered:** first non-cancelled invoice / first month with net revenue > 0
- **Choice:** first month with net revenue > 0
- **Why:** matches the active rule. 44 customers never have a positive month; they get NULL but stay in the table so joins don't drop revenue.

## 15. Retention month matching
- **Decision:** how to compare month M with M−1
- **Options considered:** LAG() (previous active month) / calendar date join
- **Choice:** join on invoice_month + 1 month
- **Why:** LAG would count a customer active in March and May as "retained" in May even though they skipped April.

## 16. AOV orders
- **Decision:** count invoices with no products (manual "M", postage-only) as orders?
- **Options considered:** product invoices only / all non-cancelled invoices
- **Choice:** all non-cancelled invoices
- **Why:** AOV = monthly net revenue ÷ orders exactly, so it uses the same revenue as KPI 1 and the KPIs check against each other. Affects 186 invoices, ~1% of orders and revenue.

## 17. Revenue per customer
- **Decision:** which summary to show
- **Options considered:** mean / median / both
- **Choice:** both, over all 4,371 known customers
- **Why:** mean (£1,894) is 3× median (£644); top customer is £279k. Either alone misleads.

## 18. Partial month
- **Decision:** Dec 2011 has only 9 days
- **Options considered:** drop / keep flagged
- **Choice:** keep, is_partial_month = true, greyed on dashboard
- **Why:** nothing dropped silently. Flag = last month in the data, not "ends before month-end", since Dec 2010 ends Dec 23 (Christmas shutdown) but is complete.

## 19. Dashboard filtering
- **Decision:** how to make KPIs respond to date and country filters
- **Options considered:** filter the KPI views / add finer views (month × country) that add up to the KPI views
- **Choice:** finer views + checks that they sum back to the official KPI views
- **Why:** KPI views have no country column. Ratios (retention, AOV) are re-aggregated as Σ numerator ÷ Σ denominator, not by averaging rates, which would weight a 9-customer month the same as a 38-customer one.

## 20. Small retention samples
- **Decision:** what to show when a filter leaves few customers
- **Options considered:** always show the rate / hide below a threshold
- **Choice:** show "—" with a note when the base is under 30
- **Why:** 27 of 37 countries have fewer than 30 customer-months at risk all year. A rate from 9 customers is noise.

## 21. Two meanings of "country"
- **Decision:** which country to filter by
- **Choice:** revenue uses the sale's country; retention and revenue per customer use the customer's main country
- **Why:** a customer has to belong to one group to be "retained" in it. Difference is 175 rows, £5.3k.

## 22. Deploy
- **Decision:** how the hosted dashboard gets its data
- **Options considered:** commit retail.duckdb / rebuild on startup / commit parquet
- **Choice:** commit retail.duckdb (8 MB)
- **Why:** instant start, no dependency on the UCI site, shows exactly the numbers that passed the checks. Risk: goes stale if SQL changes without rerunning the pipeline, so the README says to rerun before committing.

## Known caveats (not fixed)
- Dec 2011 is partial: revenue £433k from 9 days, retention 22%.
- Some cancellations may be for orders before Dec 2010, so early months' net revenue may be slightly low.
- Cancellations land in the month they happen, not the month of the original sale, because nothing links a "C" invoice back to its original invoice. So monthly net revenue shifts some money between months.
- The share of revenue with no CustomerID varies by month (8.7% in Sep 2011 to 26% in Dec 2010), so the customer KPIs (retention, revenue per customer) cover a different slice of revenue each month.
- 19 products have negative net revenue, likely from returns of items bought before Dec 2010.
- Duplicate rule is an assumption.
- "Revenue per customer" is observed revenue, not true CLV: no margin, no churn model, late joiners had less time.