# Online Retail KPIs: Analytics Engineering take-home

[![Python 3.14](https://img.shields.io/badge/Python-3.14-blue)](https://www.python.org/)
[![DuckDB 2.0.1](https://img.shields.io/badge/DuckDB-2.0.1-yellow)](https://duckdb.org/)
[![Streamlit 1.68](https://img.shields.io/badge/Streamlit-1.68-red)](https://streamlit.io/)
[![tests: passing locally](https://img.shields.io/badge/tests-passing_locally-green)](#data-quality-and-checks)

A small, reproducible analytics stack on the UCI Online Retail dataset (a UK online retailer, Dec 2010 – Dec 2011, 541,909 invoice lines): a pandas cleaning pipeline, a DuckDB warehouse, five KPIs as SQL views, and a Streamlit dashboard.

> [!TIP]
> **Live dashboard:** https://ryan-retail-kpis.streamlit.app/
> If the app has been idle, the first load can take about 40 s while it wakes up. Backup screenshots: [dashboard.pdf](dashboard.pdf).

![Online Retail KPIs dashboard: KPI tiles, monthly revenue and retention charts, top 10 products, revenue by country](docs/img/dashboard.png)

## Headline numbers

| Metric | Value | Basis |
|---|---|---|
| Net revenue | £9.74M | Dec 2010 – 9 Dec 2011 |
| Monthly retention | 39.1% | Pooled over full months, n = 10,709 customer-months |
| Average order value | £487.85 | 19,959 orders |
| Revenue per customer | £1,894 mean · £644 median | 4,371 known customers |
| Top product | Regency Cakestand 3 Tier, £164k | Net revenue, product lines only |
| Checks | 13 warehouse checks + 4 unit tests passing | See [Data quality and checks](#data-quality-and-checks) |

> [!NOTE]
> Revenue is **net of cancellations** throughout: cancellation ("C") invoices are negative lines and stay in every total ([decision #2](docs/decisions.md#2-net-vs-gross-revenue)).

> [!WARNING]
> **Dec 2011 is a partial month** (the data ends 9 Dec). It's kept and flagged with `is_partial_month`, greyed on the dashboard, and left out of the retention tile.

## Contents

- [Approach](#approach)
- [Priorities (in order)](#priorities-in-order)
- [Quick start](#quick-start)
- [Architecture](#architecture)
- [Data model](#data-model)
- [Repo map](#repo-map)
- [Key decisions and trade-offs](#key-decisions-and-trade-offs)
- [Data quality and checks](#data-quality-and-checks)
- [How to refresh](#how-to-refresh)
- [Time spent](#time-spent)
- [Done vs. deferred](#done-vs-deferred)
- [Next steps (in priority order)](#next-steps-in-priority-order)
- [Known caveats](#known-caveats)

## Approach

The backlog was meant to be bigger than 3–4 hours, so I aimed for the smallest slice I could actually trust: clean data, the 5 KPIs, a dashboard you can filter, and docs that explain every one of my decisions.

I spent most of my time on data correctness over features. Every KPI sits on top of the cleaning rules, so one wrong rule would make every number wrong. Looking at raw rows paid off: the 2 biggest orders in the dataset (£245k combined) were cancelled within about 15 minutes. That's why everything uses net revenue, and why an "active" customer means net revenue > 0 that month.

I used Claude Code to write most of the code, given the time constraint. My job was making the calls and checking the output. I verified the raw counts myself in `scratch.py`, recomputed Feb 2011 retention by hand (258 ÷ 736 = 35.05%, which matched the view), and tested the dashboard filters in the browser. The split is in [docs/ai_usage.md](docs/ai_usage.md).

## Priorities (in order)

1. Clean, reconciled data (rows and £), because every metric depends on it
2. The 5 KPIs as SQL views, so the definitions live in one place
3. Dashboard with the required filters, with no number shown if it would be misleading
4. Docs: decisions, data quality, AI usage
5. Deploy, so reviewers can click a link instead of setting anything up

## Quick start

Requires Python 3.12+ (tested on 3.14). `retail.duckdb` is committed, so you can run the dashboard without rebuilding anything.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# View the dashboard using the committed warehouse
streamlit run dashboard.py

# Rebuild everything from the raw file (optional)
# 1. Download "Online Retail.xlsx" from https://archive.ics.uci.edu/dataset/352/online+retail
#    and save it as data/raw/Online Retail.xlsx
# 2. Run the pipeline (~13 s). It prints every cleaning rule's row and £ counts,
#    and fails if any of the 13 warehouse checks fail.
python pipeline.py

# Unit tests (tiny made-up data; doesn't need the raw file)
pip install -r requirements-dev.txt
pytest
```

## Architecture

```mermaid
flowchart TD
    raw["data/raw/Online Retail.xlsx<br/>541,909 rows · not committed"]:::source
    clean["pipeline.py · clean() in pandas<br/>drop: exact duplicates · 'A' invoices · UnitPrice ≤ 0<br/>flag: is_cancellation · is_product<br/>fix: column types · StockCode case"]:::pipeline
    recon{{"reconcile()<br/>rows AND £ must add up,<br/>or the run stops (ValueError)"}}:::checks
    parquet["data/processed/sales_clean.parquet<br/>534,128 rows · not committed"]:::pipeline
    tables["retail.duckdb · build_warehouse()<br/>fact_sales · dim_product · dim_customer<br/>committed · 8 MB"]:::warehouse
    views["metrics_definitions.sql<br/>5 KPI views + 1 helper + 3 dashboard views"]:::warehouse
    checks{{"13 SQL checks<br/>each must return 0,<br/>or the build stops (ValueError)"}}:::checks
    dash["dashboard.py · Streamlit<br/>read-only, queries views only"]:::dashboard
    live["ryan-retail-kpis.streamlit.app"]:::dashboard

    raw --> clean --> recon
    recon -->|"rows + £ reconcile"| parquet
    parquet --> tables --> views --> checks
    checks -->|"all 13 pass → commit + push"| dash
    dash --> live

    classDef source fill:#eeeeee,stroke:#888888,color:#222222
    classDef pipeline fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
    classDef warehouse fill:#ede9fe,stroke:#7c3aed,color:#4c1d95
    classDef dashboard fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef checks fill:#fee2e2,stroke:#dc2626,color:#7f1d1d
```

Grey = source · blue = pipeline · purple = warehouse · green = dashboard · red = checks.

## Data model

| Table | Grain | Rows | Columns |
|---|---|---|---|
| `fact_sales` | one row per invoice line | 534,128 | invoice_no, stock_code, customer_id (nullable), country, invoice_ts, invoice_month, quantity, unit_price, line_revenue, is_cancellation, is_product |
| `dim_product` | one row per stock_code | 3,827 | stock_code, description (most frequent; ties alphabetical) |
| `dim_customer` | one row per known customer | 4,371 | customer_id, country (most frequent), first_purchase_month (first month with net revenue > 0; NULL for 44 customers) |

Every `fact_sales.stock_code` and every non-null `customer_id` matches a row in its dimension table (this is checked on every build).

<details>
<summary>All 9 views: grain and purpose</summary>

| View | Grain | Purpose |
|---|---|---|
| `customer_monthly` | customer × month | Helper. The one place the "active" rule (net revenue > 0) is defined |
| `kpi_monthly_revenue` | month | KPI 1: net revenue (plus gross sales and cancellations) |
| `kpi_monthly_retention` | month | KPI 2: % of customers active in M−1 who were also active in M |
| `kpi_monthly_aov` | month | KPI 3: net revenue ÷ non-cancelled invoices |
| `kpi_customer_revenue` | customer | KPI 4: observed revenue per customer (a CLV proxy) |
| `kpi_top_products` | product | KPI 5: products ranked by net revenue |
| `sales_by_month_country` | month × sale country | Dashboard: revenue, orders, AOV, country table |
| `retention_by_month_country` | month × customer's main country | Dashboard: retention counts (numerator and denominator) |
| `product_sales_by_month_country` | product × month × sale country | Dashboard: top products under filters |

</details>

Full definitions, edge cases, and sanity values are in [metrics_documentation.md](metrics_documentation.md).

## Repo map

<details>
<summary>Every file and what it's for</summary>

| File | What it is |
|---|---|
| `pipeline.py` | Load → clean → reconcile → build the DuckDB tables and views → run the 13 checks |
| `metrics_definitions.sql` | All views (KPI and dashboard) |
| `metrics_documentation.md` | KPI definitions, shared rules, caveats, sanity values |
| `dashboard.py` | Streamlit app (reads views only) |
| `dashboard.pdf` | Backup screenshots of the live dashboard (unfiltered, and filtered to Germany) |
| `dashboard_link.txt` | Live URL |
| `retail.duckdb` | Built warehouse, committed so the deployed app needs no raw data |
| `requirements.txt` | Pinned dependencies (what the deployed app installs) |
| `requirements-dev.txt` | Adds pytest on top of `requirements.txt`, for local testing |
| `pytest.ini` | Lets the tests import `pipeline.py` from the repo root |
| `tests/test_pipeline.py` | 4 unit tests on a tiny made-up dataset with known answers |
| `docs/decisions.md` | 22 decisions, each with options, the choice, and why |
| `docs/data_quality.md` | Every cleaning rule, with rows and £ affected |
| `docs/ai_usage.md` | What Claude did vs. what I did, changed, or verified |
| `docs/img/dashboard.png` | The dashboard screenshot used in this README |
| `NOTES.md` | Running log of decisions per block, plus my own hand checks |
| `TIMELOG.md` | Timestamps per block |
| `scratch.py` | My independent hand verification |
| `CLAUDE.md` | Project instructions for the AI assistant |

</details>

## Key decisions and trade-offs

Full list with the options I considered: [docs/decisions.md](docs/decisions.md).

- **Net revenue, not gross** ([#2](docs/decisions.md#2-net-vs-gross-revenue)). The two biggest orders (£77k and £168k) were cancelled within about 15 minutes. Gross revenue would count them and put a cancelled order at #2 in Top Products.
- **Keep rows without a CustomerID for revenue** ([#3](docs/decisions.md#3-missing-customerid)). They're 24.8% of rows but 15% of revenue, so dropping them would understate revenue. They're excluded only from the customer KPIs.
- **Active customer = net revenue > 0 in the month** ([#13](docs/decisions.md#13-active-customer)), rounded to pennies first. A fully cancelled month isn't "active", and float leftovers like 1e-13 don't count as a purchase.
- **Retention matches calendar months, not `LAG()`** ([#15](docs/decisions.md#15-retention-month-matching)). A customer who buys in March and May is not "retained" in May.
- **Uppercase StockCodes** ([#8](docs/decisions.md#8-stockcode-case)). `85123a` and `85123A` are the same product; without this, Top Products splits one item in two.
- **Dashboard filters use finer views that are checked against the KPI views** ([#19](docs/decisions.md#19-dashboard-filtering)). Ratios are re-aggregated as Σ numerator ÷ Σ denominator. Retention is hidden when fewer than 30 customers are behind it ([#20](docs/decisions.md#20-small-retention-samples)).
- **Plain SQL views instead of dbt, and a committed DuckDB file instead of a rebuild on startup** ([#1](docs/decisions.md#1-stack), [#22](docs/decisions.md#22-deploy)). No server to set up and an instant deploy. The cost is the stale-data risk covered in [How to refresh](#how-to-refresh).

## Data quality and checks

Every cleaning rule logs the rows and £ it affects ([docs/data_quality.md](docs/data_quality.md)).

> [!IMPORTANT]
> The pipeline stops with a `ValueError` unless both reconcile:
> - **Rows:** 541,909 raw − 7,781 dropped = 534,128 clean
> - **Revenue:** £9,747,747.93 raw − £10,678.92 dropped = £9,737,069.01 net

After the build, 13 SQL checks must each return 0, or the build stops with a `ValueError`. All checks raise errors rather than using `assert`, because `python -O` silently skips asserts.

- **Warehouse (6):** `fact_sales` matches the parquet on rows and £; keys are unique in both dimension tables; no fact row is missing from either dimension.
- **KPI views (4):** three revenue views add back up to `fact_sales` (within £1 of rounding); `first_purchase_month` agrees with the "active" rule in `customer_monthly`.
- **Dashboard views (3):** each month × country view adds back up to its KPI view, so the unfiltered dashboard equals the KPI views.

## How to refresh

The deployed app reads the committed `retail.duckdb`, and Streamlit Cloud redeploys on every push to `main`.

> [!WARNING]
> If you change code but don't commit a rebuilt database, the live dashboard shows stale numbers. Always commit the code change **together with** the rebuilt `retail.duckdb`, in one commit.

1. Change `pipeline.py` or `metrics_definitions.sql`.
2. Run `python pipeline.py`. It must end with `[ok] 13 warehouse checks passed`.
3. Commit the code change together with the rebuilt `retail.duckdb`, in one commit.
4. Push to `main`. Streamlit Cloud redeploys automatically.
5. Open the live link and check the headline tiles: £9.74M net revenue, 39.1% retention, £487.85 AOV (unless the change was meant to move them).

## Time spent

About 62 minutes of wall-clock time from start to deploy (22:22–23:24), and 88 in total against a 210-minute plan, working with Claude Code.

That time includes my own hand verification, done alongside each block: independent counts in `scratch.py`, Feb 2011 retention recomputed in pandas, and filter checks in the browser. What Claude did and what I did are split out in [docs/ai_usage.md](docs/ai_usage.md); timestamps are in [TIMELOG.md](TIMELOG.md).

| Block | Planned | Actual |
|---|---|---|
| 0. Repo skeleton + environment | — | 4 |
| 1. Profile raw data + cleaning pipeline | 90 (explore 30 + pipeline 60; covers blocks 1–2) | 11 |
| 2. DuckDB warehouse (fact + 2 dims) | (in block 1's 90) | 7 |
| 3. KPI views + metrics documentation | 45 | 8 |
| 4. Dashboard (10) + layout polish (8) | 45 | 18 |
| 5. Deploy + verify live app | — (not in the plan) | 6 |
| Doc fixes and commits between blocks | — | 8 |
| **Total to deploy** | **180** | **62** |
| 6. README + review + stretch tests | 30 | 11 |
| 7. Final requirements check (refresh docs, planned column, dashboard.pdf) | — | 3 |
| 8. README polish for GitHub (badges, callouts, Mermaid, screenshot) | — | 3 |
| Commits + planning between blocks 5–8 | — | 9 |
| **Total** | **210** | **88** (22:22–23:50) |

## Done vs. deferred

**Done:** cleaning pipeline with row and £ reconciliation; DuckDB star schema; the 5 KPI views; metric documentation; a filterable dashboard with the partial month flagged; public deploy; a decision log, data quality log, and AI usage log.

| Deferred | Why |
|---|---|
| **dbt** | At this size, plain views plus Python checks do the job, and setting up dbt would take a large share of a 3–4 h timebox. The move is straightforward: each view becomes a model, and each check becomes a dbt test (`unique`, `not_null`, `relationships`, plus the reconciliation checks as singular tests). |
| **Tests (partly done)** | The 13 data checks run on every build and prove the tables and views agree with each other. On top of that, 4 pytest unit tests (`tests/test_pipeline.py`) run the real pipeline on a tiny made-up dataset with hand-checkable answers: (1) retention needs consecutive calendar months, so a customer who skips a month is not retained; (2) a fully cancelled month is not "active", even when floating point leaves 5.6e-17 instead of 0; (3) reconciliation catches a silently dropped row; (4) it also catches changed money when the row count still matches. Breaking the SQL on purpose (removing the rounding, or letting retention match any later month) makes the matching test fail. Run them with `pip install -r requirements-dev.txt && pytest`. Still deferred: tests for every cleaning rule and view, and running them in CI. |
| **Scheduling / orchestration** | The dataset is static and historical, so nothing new arrives to schedule. Refreshes are manual (see [How to refresh](#how-to-refresh)). |
| **True CLV** | The data has no costs or margins, covers only 13 months, and recent customers have had little time to spend (right-censoring). Real CLV needs margin data and a predictive model (e.g. BG/NBD + Gamma-Gamma), so the dashboard shows *observed* revenue per customer and labels it a proxy. |
| **90-day repeat rate** | Customers whose first purchase came after about 10 Sep 2011 have fewer than 90 days of follow-up, so the metric needs a cohort cutoff. It's next on the list, because it measures wholesale loyalty better than month-to-month retention. |

## Next steps (in priority order)

1. **CI on every push.** Rebuild the warehouse, run the 13 checks, and fail if the committed `retail.duckdb` doesn't match the code. This removes the biggest risk to the live link (stale data). It needs a step that downloads the raw file.
2. **90-day repeat rate and cohort retention.** Month-to-month retention understates loyalty for wholesalers who order every few months.
3. **Move the views to dbt.** The 13 checks become dbt tests, and we get lineage and generated docs.
4. **Confirm assumptions with the data owners.** Are exact duplicates really double-logging? Are rows with no CustomerID guest checkouts? What exactly are the "A" invoices?
5. **True CLV**, once cost/margin data is available.

## Known caveats

- **Dec 2011 is partial** (data ends 9 Dec). It's kept, flagged with `is_partial_month`, greyed on the dashboard, and left out of the retention tile.
- **Cancellation timing:** a cancellation reduces revenue in the month it happens, not the month of the original sale, because there's no link from a "C" invoice back to the order it cancels. Some cancellations may also be for orders placed before Dec 2010, so the earliest months' net revenue may be slightly understated.
- **Missing CustomerIDs vary by month** (from about 8.7% to 26% of monthly revenue), so the customer KPIs (retention, revenue per customer) cover a changing share of revenue over time.
- **Returns in the same month as a purchase:** a customer who buys £500 and returns £600 from an older order in the same month has negative net revenue, so they count as inactive that month even though they did buy ([#13](docs/decisions.md#13-active-customer)).
- **Duplicates:** dropping exact duplicates (5,268 rows) is an assumption, not a proven fact.
- **CLV proxy:** "Revenue per customer" is observed revenue, not CLV.
- **Two meanings of "country":** revenue uses the country of each sale; retention and revenue per customer use the customer's main country ([#21](docs/decisions.md#21-two-meanings-of-country)).
