"""Streamlit dashboard for the UCI Online Retail KPIs.

Reads only the views in retail.duckdb, which pipeline.py builds.
Run locally:  streamlit run dashboard.py
Definitions:  metrics_documentation.md
"""

from pathlib import Path

import duckdb
import plotly.express as px
import streamlit as st

DB_PATH = Path(__file__).parent / "retail.duckdb"

# One-line takeaway, written by Ryan.
KEY_INSIGHT = (
    "Revenue is concentrated: EIRE brings in £263k, almost all from just 3 customers, and the "
    "median customer spends £644 vs a £1,894 mean, so a few wholesale buyers drive the business."
)

MIN_RETENTION_BASE = 30  # fewer customer-months than this and a retention rate is noise
BLUE = "#257de0"  # the one series colour
GREY = "#9c9c9c"  # Dec 2011, the partial month
FULL = "Full month"
PARTIAL = "Partial month (data ends 9 Dec 2011)"


@st.cache_resource
def get_connection():
    # One shared read-only connection: the dashboard never writes.
    return duckdb.connect(str(DB_PATH), read_only=True)


@st.cache_data
def query(sql, params):
    # A cursor per query, because Streamlit serves each viewer on its own thread.
    return get_connection().cursor().execute(sql, params).df()


def money(value):
    return f"£{value:,.0f}"


def compact_money(value):
    # Short form for the tiles so values aren't cut off: £9.74M, £164k, £1,894.
    if abs(value) >= 1_000_000:
        return f"£{value / 1_000_000:.2f}M"
    if abs(value) >= 10_000:
        return f"£{value / 1_000:.0f}k"
    return money(value)


def month_label(month):
    return month.strftime("%b '%y")  # e.g. "Jan '11"


def partial_label(is_partial):
    # Direct label on the Dec 2011 bar/point, instead of a legend.
    return "Partial" if is_partial else ""


def month_type(is_partial):
    return PARTIAL if is_partial else FULL


st.set_page_config(page_title="Online Retail KPIs", layout="wide")
st.title("Online Retail KPIs")
st.caption(
    "UK online retailer, 1 Dec 2010 – 9 Dec 2011. Revenue is net: sales minus cancellations. "
    "Definitions: metrics_documentation.md"
)
st.info(KEY_INSIGHT)

# ---- Filters -----------------------------------------------------------------
months = query(
    "SELECT DISTINCT invoice_month FROM sales_by_month_country ORDER BY invoice_month",
    [],
)
months = months["invoice_month"].tolist()
all_countries = query(
    "SELECT DISTINCT country FROM sales_by_month_country ORDER BY country", []
)
all_countries = all_countries["country"].tolist()

st.sidebar.header("Filters")
start, end = st.sidebar.select_slider(
    "Months", options=months, value=(months[0], months[-1]), format_func=month_label
)
picked = st.sidebar.multiselect("Countries (leave empty for all)", all_countries)
countries = picked or all_countries
whole_window = start == months[0] and end == months[-1]

# Every dashboard view has invoice_month and country, so one WHERE clause filters them all.
# The values go in as ? parameters, never pasted into the SQL text.
WHERE = "WHERE invoice_month BETWEEN ? AND ? AND list_contains(?, country)"
params = [start, end, countries]

sales = query(f"SELECT * FROM sales_by_month_country {WHERE}", params)
retention = query(f"SELECT * FROM retention_by_month_country {WHERE}", params)
customers = query(
    f"""
    SELECT customer_id, sum(net_revenue) AS net_revenue
    FROM customer_monthly {WHERE}
    GROUP BY customer_id""",
    params,
)
top_products = query(
    f"""
    SELECT stock_code, description, sum(net_revenue) AS net_revenue
    FROM product_sales_by_month_country {WHERE}
    GROUP BY stock_code, description
    ORDER BY net_revenue DESC
    LIMIT 10""",
    params,
)

if sales.empty:
    st.warning("No sales for this selection. Widen the months or countries.")
    st.stop()

# ---- KPI tiles ---------------------------------------------------------------
net_revenue = sales["net_revenue"].sum()
orders = sales["orders"].sum()
# Full months only: the partial Dec 2011 would drag the rate down.
full_months = retention[~retention["is_partial_month"]]
retention_base = full_months["customers_prev_month"].sum()
retained = full_months["customers_retained"].sum()

tile1, tile2, tile3, tile4, tile5 = st.columns(5)

with tile1:
    st.metric("Net revenue", compact_money(net_revenue))
    note = "Sales minus cancellations."
    if sales["is_partial_month"].any():
        note += " Includes partial Dec 2011."
    st.caption(note)

with tile2:
    # Pooled rate: total retained / total base, not an average of monthly rates.
    if retention_base >= MIN_RETENTION_BASE:
        st.metric("Monthly retention", f"{retained / retention_base:.1%}")
        st.caption(
            f"Bought again the next month. Full months only, "
            f"n = {retention_base:,} customer-months."
        )
    else:
        st.metric("Monthly retention", "—")
        st.caption(
            f"Not shown: {retention_base} customer-months in this selection, need at least "
            f"{MIN_RETENTION_BASE}. Partial Dec 2011 is excluded."
        )

with tile3:
    if orders > 0:
        st.metric("Average order value", f"£{net_revenue / orders:,.2f}")
        st.caption(f"Net revenue ÷ {orders:,} orders.")
    else:
        st.metric("Average order value", "—")
        st.caption("No orders in this selection.")

with tile4:
    if not customers.empty:
        st.metric("Revenue / customer", compact_money(customers["net_revenue"].mean()))
        period = (
            "All 13 months." if whole_window else "Selected months only, not lifetime."
        )
        st.caption(
            f"Mean. Median {money(customers['net_revenue'].median())} · "
            f"{len(customers):,} known customers. {period}"
        )
    else:
        st.metric("Revenue / customer", "—")
        st.caption("No known customers in this selection.")

with tile5:
    if not top_products.empty:
        best = top_products.iloc[0]
        st.metric("Top product", compact_money(best["net_revenue"]))
        st.caption(best["description"].title())
    else:
        st.metric("Top product", "—")
        st.caption("No product sales in this selection.")

# ---- Monthly charts ----------------------------------------------------------
left, right = st.columns(2)

with left:
    # Titles are Streamlit text (it wraps); Plotly titles get cut off in narrow columns.
    st.markdown("**Monthly net revenue**")
    monthly = sales.groupby(["invoice_month", "is_partial_month"], as_index=False)[
        "net_revenue"
    ].sum()
    monthly["month"] = monthly["invoice_month"].map(month_label)
    monthly["month_type"] = monthly["is_partial_month"].map(month_type)
    monthly["label"] = monthly["is_partial_month"].map(partial_label)
    fig = px.bar(
        monthly,
        x="month",
        y="net_revenue",
        color="month_type",
        text="label",
        color_discrete_map={FULL: BLUE, PARTIAL: GREY},
        labels={"month": "", "net_revenue": ""},
    )
    fig.update_traces(
        marker_cornerradius=4,
        textposition="outside",
        textfont_size=12,
        constraintext="none",  # don't shrink "Partial" to the bar's width
        cliponaxis=False,  # let "Partial" draw past the plot edge
        hovertemplate="%{x}: £%{y:,.0f}<extra></extra>",
    )
    fig.update_layout(
        showlegend=False,
        yaxis_tickprefix="£",
        yaxis_tickformat="~s",
        xaxis_tickangle=-45,
        margin={"t": 10, "r": 30},
    )
    st.plotly_chart(fig, width="stretch")
    st.caption("Grey = Dec 2011, a partial month (data ends 9 Dec).")

with right:
    st.markdown("**Monthly retention**")
    by_month = retention.groupby(["invoice_month", "is_partial_month"], as_index=False)[
        ["customers_prev_month", "customers_retained"]
    ].sum()
    # Same rule as the tile: hide months whose base is too small to trust.
    too_small = by_month["customers_prev_month"] < MIN_RETENTION_BASE
    if by_month.empty or too_small.all():
        st.info(
            f"Retention chart not shown: no month in this selection has {MIN_RETENTION_BASE}+ "
            f"customers in the previous month (Dec 2010 has no previous month in the data)."
        )
    else:
        by_month["retention_rate"] = (
            by_month["customers_retained"] / by_month["customers_prev_month"]
        )
        by_month.loc[too_small, "retention_rate"] = None
        by_month["month"] = by_month["invoice_month"].map(month_label)
        by_month["month_type"] = by_month["is_partial_month"].map(month_type)
        by_month["label"] = by_month["is_partial_month"].map(partial_label)
        fig = px.line(
            by_month,
            x="month",
            y="retention_rate",
            color="month_type",
            markers=True,
            text="label",
            color_discrete_map={FULL: BLUE, PARTIAL: GREY},
            custom_data=["customers_prev_month"],
            labels={"month": "", "retention_rate": ""},
        )
        fig.update_traces(
            line_width=2,
            marker_size=8,
            textposition="top center",
            textfont_size=12,
            hovertemplate="%{x}: %{y:.1%} of %{customdata[0]:,} customers<extra></extra>",
        )
        fig.update_layout(
            showlegend=False,
            yaxis_tickformat=".0%",
            xaxis_tickangle=-45,
            margin={"t": 10},
        )
        st.plotly_chart(fig, width="stretch")
        note = "Share of last month's customers who bought again this month. Grey = partial Dec 2011."
        if too_small.any():
            note += (
                f" {too_small.sum()} month(s) hidden: fewer than {MIN_RETENTION_BASE} "
                f"customers in the previous month."
            )
        st.caption(note)

# ---- Products and countries --------------------------------------------------
left, right = st.columns(2)

with left:
    st.markdown("**Top 10 products by net revenue**")
    if not top_products.empty:
        # Title case is narrower than ALL CAPS, so long product names fit better.
        top_products["product"] = top_products["description"].str.title()
        fig = px.bar(
            top_products,
            x="net_revenue",
            y="product",
            orientation="h",
            labels={"net_revenue": "", "product": ""},
        )
        fig.update_traces(
            marker_color=BLUE,
            marker_cornerradius=4,
            hovertemplate="%{y}: £%{x:,.0f}<extra></extra>",
        )
        fig.update_yaxes(categoryorder="total ascending")  # biggest at the top
        # Axis ticks read £2k, £150k.
        fig.update_layout(xaxis_tickprefix="£", xaxis_tickformat="~s", margin={"t": 10})
        st.plotly_chart(fig, width="stretch")

with right:
    st.markdown("**Revenue by country**")
    by_country = sales.groupby("country", as_index=False)[
        ["net_revenue", "orders"]
    ].sum()
    # AOV per country; a country with only cancellations has 0 orders, so leave AOV blank.
    by_country["aov"] = by_country["net_revenue"] / by_country["orders"].where(
        by_country["orders"] > 0
    )
    by_country["share"] = by_country["net_revenue"] / by_country["net_revenue"].sum()
    by_country = by_country.sort_values("net_revenue", ascending=False)
    # Short column names so the table fits narrow layouts.
    by_country.columns = ["Country", "Net revenue", "Orders", "AOV", "Share"]
    # Fit the table to its rows (35px per row, plus the header), up to 400px, so one
    # selected country doesn't leave a block of empty rows.
    table_height = min(400, 35 * (len(by_country) + 1) + 3)
    st.dataframe(
        by_country.style.format(
            {
                "Net revenue": "£{:,.0f}",
                "Orders": "{:,}",
                "AOV": "£{:,.2f}",
                "Share": "{:.1%}",
            },
            na_rep="—",
        ),
        hide_index=True,
        height=table_height,
    )

# ---- Notes -------------------------------------------------------------------
st.caption(
    "**How filters apply.** Revenue, AOV, top products and the country table use the country of "
    "each sale. Retention and revenue per customer use each customer's main country (the two "
    "differ on 175 rows, £5.3k). Retention and revenue per customer exclude the 25% of rows with "
    "no CustomerID. Dec 2011 is partial (data ends 9 Dec): greyed in charts and left out of the "
    "retention tile."
)
