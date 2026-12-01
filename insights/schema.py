"""
Describes the database to the language model.

The model never sees the actual sales data while writing SQL, only the
table structure, a few example values and a business glossary.

Why this matters: the model can only write correct SQL if it knows the
exact table and column names, the real category/brand/region spellings,
and what business words like "sales" or "last quarter" mean here.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from datetime import date

# Date helpers are shared with demo_answers so both use the same date ranges.
from .demo_answers import _last_quarter, _month_start
# Even this setup step reads the database through the read-only connection.
from .sql_guard import connect_read_only

# Template for the table description. The {regions}, {categories} and {brands}
# placeholders are filled in from the real database in get_schema_context().
# Listing the allowed values stops the model guessing spellings
# (e.g. "Womens" instead of "Women's").
SCHEMA_DESCRIPTION = """
Table stores (10 Florida stores)
  store_id INTEGER PK, store_name TEXT, city TEXT,
  region TEXT  -- one of: {regions}
  square_feet INTEGER, open_date TEXT 'YYYY-MM-DD'

Table products (~300 items)
  product_id INTEGER PK, sku TEXT, product_name TEXT,
  department TEXT  -- 'Apparel' or 'Home'
  category TEXT    -- one of: {categories}
  brand TEXT       -- one of: {brands}
  compare_at_price REAL  -- typical full price at other retailers
  ticket_price REAL      -- Verdi's everyday off-price

Table sales (one row per store, product and day with sales)
  sale_id INTEGER PK, sale_date TEXT 'YYYY-MM-DD',
  store_id INTEGER FK -> stores, product_id INTEGER FK -> products,
  units INTEGER, gross_revenue REAL, discount_amount REAL,
  net_revenue REAL  -- gross_revenue - discount_amount
"""

# Business glossary: how this retailer defines common words. The date ranges
# are worked out in Python (below) and written in as exact dates, because
# language models are unreliable at date arithmetic. "Today" is the last day
# in the data, not the real date, so the demo always makes sense.
GLOSSARY = """
Business rules:
- "Sales" or "revenue" means SUM(net_revenue) unless the user says gross.
- "Discount rate" means SUM(discount_amount) / SUM(gross_revenue).
- Data covers {min_date} to {max_date}. Treat {max_date} as "today".
- Use these exact date ranges (start inclusive, end exclusive):
  - "This month" ({this_month_label}): sale_date >= '{this_month}' AND sale_date < '{next_month}'
  - "Last month" ({last_month_label}): sale_date >= '{last_month}' AND sale_date < '{this_month}'
  - "Last quarter" ({quarter_label}, a calendar quarter): sale_date >= '{q_start}' AND sale_date < '{q_end}'
  - "Year to date": sale_date >= '{max_year}-01-01'
- "Month over month" = compare {this_month_label} with {last_month_label}, unless told otherwise.
- A month name without a year means its most recent occurrence in the data.
"""


# lru_cache remembers the result for a given db_path, so the database is only
# queried once per app process, not on every Streamlit rerun.
@lru_cache(maxsize=1)
def get_schema_context(db_path: Path) -> dict:
    """Build the schema text (with real category names and dates) once."""
    con = connect_read_only(db_path)
    try:
        # Small helper: run a query and turn the first column into a
        # comma-separated, quoted list, e.g. "'Bath', 'Bedding', 'Decor'".
        def distinct(sql: str) -> str:
            return ", ".join(f"'{r[0]}'" for r in con.execute(sql).fetchall())

        regions = distinct("SELECT DISTINCT region FROM stores ORDER BY 1")
        categories = distinct("SELECT DISTINCT category FROM products ORDER BY 1")
        brands = distinct("SELECT DISTINCT brand FROM products ORDER BY 1")
        # First and last sale dates, e.g. ('2025-12-01', '2026-11-30').
        min_date, max_date = con.execute(
            "SELECT MIN(sale_date), MAX(sale_date) FROM sales"
        ).fetchone()
    finally:
        con.close()

    # Fill the real values into the table description.
    schema = SCHEMA_DESCRIPTION.format(regions=regions, categories=categories, brands=brands)
    # Work out the relative date ranges here so the model doesn't have to
    today = date.fromisoformat(max_date)
    this_month, last_month = _month_start(today), _month_start(today, 1)
    # First day of next month. (today.month == 12) is True/False, which counts
    # as 1/0, so the year goes up by one only in December; month % 12 + 1
    # turns 12 into 1 and otherwise adds one.
    next_month = _month_start(date(today.year + (today.month == 12), today.month % 12 + 1, 1))
    q_start, q_end, quarter_label = _last_quarter(today)
    glossary = GLOSSARY.format(
        min_date=min_date, max_date=max_date, max_year=today.year,
        this_month=this_month, next_month=next_month, last_month=last_month,
        # f"{d:%B %Y}" formats a date as e.g. "November 2026".
        this_month_label=f"{this_month:%B %Y}", last_month_label=f"{last_month:%B %Y}",
        q_start=q_start, q_end=q_end, quarter_label=quarter_label,
    )
    return {
        "text": schema.strip() + "\n" + glossary.strip(),  # sent to the model
        "min_date": min_date,  # shown in the sidebar
        "max_date": max_date,  # used as "today" by the demo answers
    }
