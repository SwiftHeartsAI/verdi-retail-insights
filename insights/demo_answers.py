"""
Pre-written, tested SQL for the five example questions.

Used in Demo mode (or when Azure OpenAI is unreachable) so the demo still
works with no internet. The queries go through exactly the same safety
layer as AI-generated ones. Dates are worked out from the latest date in
the data, so "last quarter" and "this month" stay correct.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

# The example buttons on the main page. Demo answers are matched on this
# exact text, so the button labels and the lookup below always agree.
EXAMPLE_QUESTIONS = [
    "Top 5 categories by revenue last quarter",
    "Which stores had the biggest drop in sales month over month?",
    "Monthly revenue trend for Home vs Apparel",
    "Which brands have the highest average discount rate?",
    "Best-selling products in the Tampa Bay region this month",
]


def money(x: float) -> str:
    """$1.2M / $45.3K style formatting for summaries."""
    if abs(x) >= 1_000_000:  # underscores in numbers are just for readability
        return f"${x / 1_000_000:.1f}M"
    if abs(x) >= 1_000:
        return f"${x / 1_000:.1f}K"
    return f"${x:,.0f}"  # e.g. $950 (the comma adds thousands separators)


def _month_start(d: date, months_back: int = 0) -> date:
    """First day of d's month, optionally a number of months earlier.

    Example: _month_start(date(2026, 1, 15), 1) -> 2025-12-01. If going back
    takes the month to 0 or below, wrap round to the previous year.
    """
    y, m = d.year, d.month - months_back
    while m <= 0:
        m += 12
        y -= 1
    return date(y, m, 1)


def _last_quarter(d: date) -> tuple[date, date, str]:
    """Start (inclusive), end (exclusive) and label of the last full quarter."""
    # First month of d's quarter: Jan-Mar -> 1, Apr-Jun -> 4, Jul-Sep -> 7,
    # Oct-Dec -> 10. (// is whole-number division.)
    q_start_month = 3 * ((d.month - 1) // 3) + 1
    this_q = date(d.year, q_start_month, 1)
    # The previous quarter starts three months before this one, and ends
    # where this one begins.
    start = _month_start(this_q, 3)
    label = f"Q{(start.month - 1) // 3 + 1} {start.year}"  # e.g. "Q3 2026"
    return start, this_q, label


def get_demo_answer(question: str, max_date: str) -> dict | None:
    """Return {"sql", "summarise"} for a known example question, else None."""
    # "Today" is the last date in the data, the same rule the model is given.
    today = date.fromisoformat(max_date)
    this_month = _month_start(today)
    last_month = _month_start(today, 1)
    q_start, q_end, q_label = _last_quarter(today)

    # Each branch sets `sql` (the query) and defines a `summarise` function
    # that writes the answer sentence from the real result rows. The function
    # is returned rather than called here because the query hasn't run yet.
    # The dates are put into the SQL with f-strings; that's safe here because
    # they come from our own code, never from user input.

    # Q1: top 5 categories by net revenue in the last full quarter.
    if question == EXAMPLE_QUESTIONS[0]:
        sql = f"""
SELECT p.category,
       ROUND(SUM(s.net_revenue), 2) AS net_revenue,
       SUM(s.units) AS units
FROM sales s
JOIN products p ON p.product_id = s.product_id
WHERE s.sale_date >= '{q_start}' AND s.sale_date < '{q_end}'
GROUP BY p.category
ORDER BY net_revenue DESC
LIMIT 5"""

        def summarise(df: pd.DataFrame) -> str:
            top = df.iloc[0]  # first row = highest revenue (query sorts DESC)
            return (f"In {q_label}, {top['category']} led all categories with "
                    f"{money(top['net_revenue'])} in net revenue, followed by "
                    f"{df.iloc[1]['category']} ({money(df.iloc[1]['net_revenue'])}).")

    # Q2: each store's revenue this month vs last month, biggest drop first.
    # The CTE ("WITH monthly AS ...") adds up both months per store in one
    # pass, using CASE to put each sale in the right month's total.
    elif question == EXAMPLE_QUESTIONS[1]:
        sql = f"""
WITH monthly AS (
    SELECT st.store_name,
           SUM(CASE WHEN s.sale_date >= '{last_month}' AND s.sale_date < '{this_month}'
                    THEN s.net_revenue ELSE 0 END) AS prior_month,
           SUM(CASE WHEN s.sale_date >= '{this_month}' THEN s.net_revenue ELSE 0 END) AS latest_month
    FROM sales s
    JOIN stores st ON st.store_id = s.store_id
    WHERE s.sale_date >= '{last_month}'
    GROUP BY st.store_name
)
SELECT store_name,
       ROUND(prior_month, 2) AS prior_month_revenue,
       ROUND(latest_month, 2) AS latest_month_revenue,
       ROUND(100.0 * (latest_month - prior_month) / prior_month, 1) AS pct_change
FROM monthly
ORDER BY pct_change ASC"""

        def summarise(df: pd.DataFrame) -> str:
            worst = df.iloc[0]  # sorted ascending, so the biggest drop is first
            # (df["pct_change"] > 0) is a column of True/False; .sum() counts the Trues.
            growing = int((df["pct_change"] > 0).sum())
            return (f"{worst['store_name']} had the biggest drop, down "
                    f"{abs(worst['pct_change']):.1f}% from {last_month:%B} to {this_month:%B}, "
                    f"while {growing} of {len(df)} stores grew.")

    # Q3: monthly net revenue for each department (Home and Apparel),
    # which the chart code draws as two lines.
    elif question == EXAMPLE_QUESTIONS[2]:
        sql = """
SELECT strftime('%Y-%m', s.sale_date) AS month,
       p.department,
       ROUND(SUM(s.net_revenue), 2) AS net_revenue
FROM sales s
JOIN products p ON p.product_id = s.product_id
GROUP BY month, p.department
ORDER BY month, p.department"""

        def summarise(df: pd.DataFrame) -> str:
            # Full-year total per department.
            totals = df.groupby("department")["net_revenue"].sum()
            # The single row (month + department) with the highest revenue.
            peak = df.loc[df["net_revenue"].idxmax()]
            # "2026-12" -> "December 2026"
            peak_month = date.fromisoformat(peak["month"] + "-01").strftime("%B %Y")
            return (f"Apparel brought in {money(totals.get('Apparel', 0))} and Home "
                    f"{money(totals.get('Home', 0))} over the year; the single biggest month was "
                    f"{peak_month} for {peak['department']} at {money(peak['net_revenue'])}.")

    # Q4: brands ranked by discount rate (total discount / total gross revenue).
    elif question == EXAMPLE_QUESTIONS[3]:
        sql = """
SELECT p.brand,
       ROUND(100.0 * SUM(s.discount_amount) / SUM(s.gross_revenue), 1) AS discount_rate_pct,
       ROUND(SUM(s.net_revenue), 2) AS net_revenue
FROM sales s
JOIN products p ON p.product_id = s.product_id
GROUP BY p.brand
ORDER BY discount_rate_pct DESC
LIMIT 10"""

        def summarise(df: pd.DataFrame) -> str:
            top = df.iloc[0]
            return (f"{top['brand']} carries the heaviest markdowns at an average "
                    f"{top['discount_rate_pct']:.1f}% discount rate, ahead of "
                    f"{df.iloc[1]['brand']} at {df.iloc[1]['discount_rate_pct']:.1f}%.")

    # Q5: top 10 products by units sold in Tampa Bay stores this month.
    # Joins all three tables: sales -> products (name) and sales -> stores (region).
    elif question == EXAMPLE_QUESTIONS[4]:
        sql = f"""
SELECT p.product_name,
       p.category,
       SUM(s.units) AS units_sold,
       ROUND(SUM(s.net_revenue), 2) AS net_revenue
FROM sales s
JOIN products p ON p.product_id = s.product_id
JOIN stores st ON st.store_id = s.store_id
WHERE st.region = 'Tampa Bay' AND s.sale_date >= '{this_month}'
GROUP BY p.product_id
ORDER BY units_sold DESC
LIMIT 10"""

        def summarise(df: pd.DataFrame) -> str:
            top = df.iloc[0]
            return (f"In Tampa Bay this {this_month:%B}, the best seller is the "
                    f"{top['product_name']} with {int(top['units_sold']):,} units "
                    f"({money(top['net_revenue'])}).")

    # Not one of the examples: no demo answer.
    else:
        return None

    return {"sql": sql.strip(), "summarise": summarise}
