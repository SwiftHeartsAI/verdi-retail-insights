"""
Generate a realistic, fully synthetic retail dataset for Verdi Home and Style.

Creates data/verdi_retail.db (SQLite) with three tables:
  stores   - 10 Florida stores grouped into regions
  products - ~300 apparel and home products with brand and prices
  sales    - one row per store, product and day that had sales
             (12 months: 1 Dec 2025 to 30 Nov 2026)

Patterns baked in so demo questions have interesting answers:
  * December holiday peak and a Black Friday spike
  * Florida "season" lift Jan-Apr (winter visitors), summer dip
  * Back-to-school bump in August for Kids and Shoes
  * Outdoor strong in spring, Bedding/Decor strong before the holidays
  * Bigger stores sell more; weekends sell more
  * Heavier clearance markdowns at the end of each season
  * Fort Myers dips sharply in November 2026 (remodel) and Lakeland
    softens (new competitor) while other stores grow; Jacksonville
    loses a few days in September 2026 (storm closure)

Run:  python generate_data.py
A fixed random seed means the database is identical every time.

The idea in one line: for every day x store x product we multiply together a
set of "factors" (weekend, season, store size, product popularity...) to get
the expected number of units, then draw a random whole number around that.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 42
DB_PATH = Path(__file__).parent / "data" / "verdi_retail.db"
START_DATE = "2025-12-01"
END_DATE = "2026-11-30"

# One random number generator for the whole script. Because it starts from a
# fixed seed, every "random" choice comes out the same on every run.
rng = np.random.default_rng(SEED)

# --------------------------------------------------------------------------
# 1. Stores
# --------------------------------------------------------------------------
STORES = [
    # id, name, city, region, square_feet, open_date
    (1, "Verdi Tampa Westshore", "Tampa", "Tampa Bay", 32000, "2012-03-15"),
    (2, "Verdi St. Petersburg", "St. Petersburg", "Tampa Bay", 26000, "2015-09-01"),
    (3, "Verdi Bradenton", "Bradenton", "Tampa Bay", 28000, "2009-05-20"),
    (4, "Verdi Sarasota", "Sarasota", "Southwest FL", 30000, "2010-11-05"),
    (5, "Verdi Fort Myers", "Fort Myers", "Southwest FL", 27000, "2014-02-10"),
    (6, "Verdi Naples", "Naples", "Southwest FL", 24000, "2017-10-12"),
    (7, "Verdi Orlando Millenia", "Orlando", "Central FL", 35000, "2011-06-18"),
    (8, "Verdi Lakeland", "Lakeland", "Central FL", 22000, "2019-04-03"),
    (9, "Verdi Boca Raton", "Boca Raton", "Southeast FL", 29000, "2016-08-22"),
    (10, "Verdi Jacksonville", "Jacksonville", "North FL", 31000, "2013-01-28"),
]
stores = pd.DataFrame(
    STORES,
    columns=["store_id", "store_name", "city", "region", "square_feet", "open_date"],
)

# --------------------------------------------------------------------------
# 2. Products
# --------------------------------------------------------------------------
# department -> category -> (item types, ticket price range, relative demand)
# "Relative demand" scales how much a category sells: Women's (1.6) sells
# about twice as much as Outdoor (0.6), all else being equal.
CATALOG = {
    "Apparel": {
        "Women's": (["Maxi Dress", "Linen Blouse", "Capri Pant", "Cardigan", "Swim One-Piece", "Tunic Top"], (14, 45), 1.6),
        "Men's": (["Polo Shirt", "Chino Short", "Camp Shirt", "Performance Tee", "Swim Trunk", "Quarter-Zip"], (12, 40), 1.1),
        "Kids": (["Graphic Tee", "Denim Short", "Play Dress", "Hoodie", "Pajama Set", "Rash Guard"], (8, 25), 1.0),
        "Shoes": (["Sandal", "Sneaker", "Wedge", "Boat Shoe", "Flip Flop", "Loafer"], (15, 60), 0.8),
        "Accessories": (["Sun Hat", "Tote Bag", "Sunglasses", "Scarf", "Crossbody Bag", "Beach Towel Wrap"], (6, 30), 0.9),
    },
    "Home": {
        "Bedding": (["Quilt Set", "Sheet Set", "Throw Blanket", "Pillow Pair", "Duvet Cover", "Coverlet"], (20, 80), 0.7),
        "Bath": (["Towel Set", "Bath Rug", "Shower Curtain", "Bath Sheet", "Vanity Tray", "Robe"], (8, 35), 0.8),
        "Kitchen": (["Dinnerware Set", "Glass Tumbler Set", "Cutting Board", "Nonstick Skillet", "Serving Bowl", "Table Runner"], (8, 50), 0.8),
        "Decor": (["Coastal Wall Art", "Ceramic Vase", "Candle", "Throw Pillow", "Picture Frame", "Faux Plant"], (8, 45), 0.9),
        "Outdoor": (["Patio Cushion", "Outdoor Rug", "Lantern", "Planter", "Beach Chair", "Cooler Bag"], (12, 70), 0.6),
    },
}
# Fictional brand names for each department.
BRANDS = {
    "Apparel": ["Coastline & Co", "Palm Avenue", "Sunward", "Harbor Thread", "Mira Bay", "Sandpiper Kids"],
    "Home": ["Verdi Home", "Driftwood Living", "Seagrass", "Casa Lumen", "Tidewater", "Gulfside Goods"],
}
# Used to build varied product names, e.g. "Sunward Breezy Maxi Dress".
ADJECTIVES = ["Classic", "Coastal", "Everyday", "Breezy", "Essential", "Tropical", "Soft", "Modern", "Woven", "Relaxed"]

product_rows = []
pid = 1  # running product ID
for dept, cats in CATALOG.items():
    # Unpack each category's tuple: item list, (low, high) price, demand weight.
    for cat, (items, (lo, hi), demand) in cats.items():
        # ~30 products per category
        for _ in range(30):
            item = rng.choice(items)
            # The kids brand only appears on Kids products
            adult_brands = [b for b in BRANDS[dept] if b != "Sandpiper Kids"]
            brand = rng.choice(adult_brands)
            if cat == "Kids" and rng.random() < 0.5:  # half of Kids items
                brand = "Sandpiper Kids"
            # Random whole-dollar price in the category's range, minus a cent
            # (e.g. 24.99) for a realistic retail price.
            ticket = round(float(rng.uniform(lo, hi)), 0) - 0.01
            # Off-price: "compare at" price is 20-60% above what we charge
            compare_at = round(ticket / (1 - rng.uniform(0.20, 0.60)), 0) - 0.01
            product_rows.append(
                {
                    "product_id": pid,
                    "sku": f"VH-{dept[0]}{pid:05d}",  # e.g. VH-A00001 (A=Apparel, H=Home)
                    "product_name": f"{brand} {rng.choice(ADJECTIVES)} {item}",
                    "department": dept,
                    "category": cat,
                    "brand": brand,
                    "compare_at_price": compare_at,
                    "ticket_price": ticket,
                    # hidden demand weight, not stored in the database.
                    # The category weight times a random factor (lognormal:
                    # always positive, most items near 1, a few big sellers).
                    "_demand": demand * rng.lognormal(0, 0.5),
                }
            )
            pid += 1
products = pd.DataFrame(product_rows)

# --------------------------------------------------------------------------
# 3. Daily sales
# --------------------------------------------------------------------------
dates = pd.date_range(START_DATE, END_DATE, freq="D")  # every day in the year
month = dates.month.to_numpy()  # month number (1-12) for each day

# Seasonality by department/category (index 1..12 = month)
# Index 0 is unused padding so that BASE_SEASON[month] works directly
# (e.g. BASE_SEASON[12] = 1.55 for the December holiday peak).
BASE_SEASON = np.array([0, 1.15, 1.20, 1.25, 1.15, 0.95, 0.80, 0.78, 0.92, 0.85, 0.90, 1.15, 1.55])
# Extra multipliers for particular categories in particular months.
CATEGORY_BOOST = {
    "Kids": {8: 1.45},     # back to school
    "Shoes": {8: 1.30},    # back to school
    "Outdoor": {3: 1.50, 4: 1.55, 5: 1.35, 12: 0.60, 1: 0.70},  # spring high, winter low
    "Bedding": {11: 1.35, 12: 1.30},  # holiday guests and gifting
    "Decor": {11: 1.30, 12: 1.40},    # holiday decorating
    "Women's": {3: 1.15, 4: 1.15},    # spring wardrobe
}

def day_factor(d: pd.Timestamp) -> float:
    """Weekend lift plus holiday spikes."""
    # day_of_week: Monday=0 ... Saturday=5, Sunday=6. Weekdays get 1.0.
    f = {5: 1.35, 6: 1.25}.get(d.day_of_week, 1.0)  # Sat, Sun
    if d.month == 12 and 15 <= d.day <= 24:
        f *= 1.6  # last-minute holiday shopping
    if d.month == 12 and d.day == 25:
        f = 0.0  # stores closed
    if d == pd.Timestamp("2026-11-27"):
        f *= 2.8  # Black Friday
    return f

# One factor per day.
day_f = np.array([day_factor(d) for d in dates])

# Store factor: size plus a little personality
# (size relative to a 28,000 sq ft store, times a random 0.9-1.1).
store_f = (stores["square_feet"] / 28000).to_numpy() * rng.uniform(0.9, 1.1, len(stores))

# Build the full (day x store x product) grid as arrays, then sample sales
n_d, n_s, n_p = len(dates), len(stores), len(products)
# Season table per product: one row per product, one column per month (0-12).
cat_season = np.ones((n_p, 13))
for i, cat in enumerate(products["category"]):
    cat_season[i] = BASE_SEASON
    for m, boost in CATEGORY_BOOST.get(cat, {}).items():
        cat_season[i, m] *= boost

# Store-specific events by (store_id, month) and closure days
# Rows are store positions (0-9, so store_id minus 1), columns are months.
store_month_adj = np.ones((n_s, 13))
store_month_adj[4, 11] = 0.62  # Fort Myers remodel, Nov 2026 (latest month)
store_month_adj[7, 11] = 0.78  # Lakeland soft in Nov 2026 (new competitor)
# True where a store is closed on a day: (days, stores).
store_closed = np.zeros((n_d, n_s), dtype=bool)
closed_days = (dates >= "2026-09-23") & (dates <= "2026-09-27")
store_closed[closed_days, 9] = True  # Jacksonville storm closure

demand = products["_demand"].to_numpy()
# expected units: shape (days, stores, products)
# This uses numpy "broadcasting": each factor is reshaped with None (a new
# axis of size 1) so it lines up with the right dimension, and numpy
# multiplies them into one 3-D grid (365 x 10 x 300, about 1.1M cells)
# without any Python loops.
#   day_f[:, None, None]              varies by day only
#   store_f[None, :, None]            varies by store only
#   store_month_adj[:, month].T       picks each day's month -> (days, stores)
#   demand[None, None, :]             varies by product only
#   cat_season[:, month].T            picks each day's month -> (days, products)
# 0.55 is an overall scale chosen to give realistic daily volumes.
lam = (
    0.55
    * day_f[:, None, None]
    * store_f[None, :, None]
    * store_month_adj[:, month].T[:, :, None]
    * demand[None, None, :]
    * cat_season[:, month].T[:, None, :]
)
lam[store_closed] = 0.0  # closed stores sell nothing
# Poisson draws a random whole number of units for each cell, averaging lam.
# This gives realistic noise: lots of 0s and 1s, occasional bigger days.
units = rng.poisson(lam)

# Keep only cells where something sold: np.nonzero gives the (day, store,
# product) positions, which become the rows of the sales table.
d_idx, s_idx, p_idx = np.nonzero(units)
u = units[d_idx, s_idx, p_idx]
price = products["ticket_price"].to_numpy()[p_idx]
gross = u * price

# Markdowns: small everyday promo, heavier clearance at season end
# (month -> discount rate; months not listed get 5%).
CLEARANCE = {1: 0.22, 2: 0.15, 7: 0.25, 8: 0.20, 11: 0.10, 12: 0.08}
sale_month = month[d_idx]
base_disc = np.vectorize(lambda m: CLEARANCE.get(m, 0.05))(sale_month)
# Add a little random variation, then keep the rate between 0% and 50%.
disc_rate = np.clip(base_disc + rng.normal(0, 0.03, len(u)), 0, 0.5)
# Some brands are promoted harder than others
# (this is the story behind the "highest discount rate" example question).
brand_push = {"Palm Avenue": 0.06, "Casa Lumen": 0.05, "Mira Bay": 0.03}
disc_rate += products["brand"].map(brand_push).fillna(0).to_numpy()[p_idx]
discount = np.round(gross * disc_rate, 2)

# Assemble the sales table from the arrays (one row per day/store/product sold).
sales = pd.DataFrame(
    {
        "sale_date": dates[d_idx].strftime("%Y-%m-%d"),
        "store_id": stores["store_id"].to_numpy()[s_idx],
        "product_id": products["product_id"].to_numpy()[p_idx],
        "units": u,
        "gross_revenue": np.round(gross, 2),
        "discount_amount": discount,
        "net_revenue": np.round(gross - discount, 2),
    }
)
sales.insert(0, "sale_id", np.arange(1, len(sales) + 1))  # IDs 1, 2, 3, ... as the first column

# --------------------------------------------------------------------------
# 4. Write to SQLite
# --------------------------------------------------------------------------
# Start from a fresh file each time so the result is always the same.
DB_PATH.parent.mkdir(exist_ok=True)
if DB_PATH.exists():
    DB_PATH.unlink()

with sqlite3.connect(DB_PATH) as con:
    # Create the tables ourselves (rather than letting pandas guess) so the
    # column types, primary keys and foreign keys are exactly as intended.
    con.executescript(
        """
        CREATE TABLE stores (
            store_id     INTEGER PRIMARY KEY,
            store_name   TEXT NOT NULL,
            city         TEXT NOT NULL,
            region       TEXT NOT NULL,
            square_feet  INTEGER,
            open_date    TEXT
        );
        CREATE TABLE products (
            product_id        INTEGER PRIMARY KEY,
            sku               TEXT NOT NULL,
            product_name      TEXT NOT NULL,
            department        TEXT NOT NULL,   -- 'Apparel' or 'Home'
            category          TEXT NOT NULL,
            brand             TEXT NOT NULL,
            compare_at_price  REAL,            -- typical full price elsewhere
            ticket_price      REAL             -- Verdi's everyday off-price
        );
        CREATE TABLE sales (
            sale_id          INTEGER PRIMARY KEY,
            sale_date        TEXT NOT NULL,    -- 'YYYY-MM-DD'
            store_id         INTEGER NOT NULL REFERENCES stores(store_id),
            product_id       INTEGER NOT NULL REFERENCES products(product_id),
            units            INTEGER NOT NULL,
            gross_revenue    REAL NOT NULL,    -- units * ticket_price
            discount_amount  REAL NOT NULL,    -- markdowns and promotions
            net_revenue      REAL NOT NULL     -- gross_revenue - discount_amount
        );
        """
    )
    # Load the rows. if_exists="append" adds to the tables created above.
    stores.to_sql("stores", con, if_exists="append", index=False)
    products.drop(columns="_demand").to_sql("products", con, if_exists="append", index=False)
    # chunksize writes the ~486k sales rows in batches of 50k to limit memory use.
    sales.to_sql("sales", con, if_exists="append", index=False, chunksize=50_000)
    # Indexes make filtering by date, store or product fast. They are added
    # after loading because inserting into an indexed table is slower.
    con.executescript(
        """
        CREATE INDEX idx_sales_date    ON sales(sale_date);
        CREATE INDEX idx_sales_store   ON sales(store_id);
        CREATE INDEX idx_sales_product ON sales(product_id);
        """
    )

# Print a short summary so you can see the build worked.
size_mb = DB_PATH.stat().st_size / 1_000_000
print(f"Created {DB_PATH.name}: {len(stores)} stores, {len(products)} products, "
      f"{len(sales):,} sales rows, {size_mb:.1f} MB")
print(f"Net revenue total: ${sales['net_revenue'].sum():,.0f}")
