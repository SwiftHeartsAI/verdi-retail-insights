"""
Describes the database to the language model.

The model never sees the actual sales data while writing SQL, only the
table structure, a few example values and a business glossary.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from datetime import date

from .demo_answers import _last_quarter, _month_start
from .sql_guard import connect_read_only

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


@lru_cache(maxsize=1)
def get_schema_context(db_path: Path) -> dict:
    """Build the schema text (with real category names and dates) once."""
    con = connect_read_only(db_path)
    try:
        def distinct(sql: str) -> str:
            return ", ".join(f"'{r[0]}'" for r in con.execute(sql).fetchall())

        regions = distinct("SELECT DISTINCT region FROM stores ORDER BY 1")
        categories = distinct("SELECT DISTINCT category FROM products ORDER BY 1")
        brands = distinct("SELECT DISTINCT brand FROM products ORDER BY 1")
        min_date, max_date = con.execute(
            "SELECT MIN(sale_date), MAX(sale_date) FROM sales"
        ).fetchone()
    finally:
        con.close()

    schema = SCHEMA_DESCRIPTION.format(regions=regions, categories=categories, brands=brands)
    # Work out the relative date ranges here so the model doesn't have to
    today = date.fromisoformat(max_date)
    this_month, last_month = _month_start(today), _month_start(today, 1)
    next_month = _month_start(date(today.year + (today.month == 12), today.month % 12 + 1, 1))
    q_start, q_end, quarter_label = _last_quarter(today)
    glossary = GLOSSARY.format(
        min_date=min_date, max_date=max_date, max_year=today.year,
        this_month=this_month, next_month=next_month, last_month=last_month,
        this_month_label=f"{this_month:%B %Y}", last_month_label=f"{last_month:%B %Y}",
        q_start=q_start, q_end=q_end, quarter_label=quarter_label,
    )
    return {
        "text": schema.strip() + "\n" + glossary.strip(),
        "min_date": min_date,
        "max_date": max_date,
    }
