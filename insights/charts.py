"""
Automatic chart selection.

Looks at the shape of the result and picks the simplest useful chart:
  * a time column (month/date/week) plus numbers  -> line chart
    (one line per group if there is also a short text column, e.g. department)
  * one text column plus a number                 -> horizontal bar chart, sorted
  * anything else (single value, wide tables)     -> no chart, table only

Charts are built with Altair, which describes a chart as "data + mark
(line, bar, point) + encodings (which column goes on x, y, colour)".
"""

from __future__ import annotations

import re

import altair as alt
import pandas as pd

BRAND_COLOR = "#1f2a44"  # Verdi navy, used for single-series charts
# Validated colourblind-friendly categorical order (fixed, never cycled)
CATEGORICAL = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]

# A column counts as "time" only if BOTH its name and its values look like time.
# Name: contains month/date/day/... as a whole word part, e.g. "month",
# "sale_date", "week_start" (the (^|_) and ($|_) stop "monday" matching "day").
TIME_NAME = re.compile(r"(^|_)(month|date|day|week|quarter|year|period)($|_)", re.IGNORECASE)
# Values: "2026", "2026-11", "2026-11-30", "2026Q3" or "2026-Q3".
TIME_VALUE = re.compile(r"^\d{4}(-\d{2})?(-\d{2})?$|^\d{4}-?Q\d$")
# Columns that are identifiers, not measures worth charting
ID_NAME = re.compile(r"(^|_)id$", re.IGNORECASE)


def _pretty(col: str) -> str:
    """net_revenue -> Net revenue, pct_change -> Change (%)"""
    c = col.lower()
    if c.startswith("pct_"):
        c = c[4:] + " (%)"   # drop the "pct_" prefix
    elif c.endswith("_pct"):
        c = c[:-4] + " (%)"  # drop the "_pct" suffix
    return c.replace("_", " ").strip().capitalize()


def _is_time(df: pd.DataFrame, col: str) -> bool:
    """True if the column's name and its first 20 values both look like dates."""
    sample = df[col].dropna().astype(str).head(20)
    return bool(TIME_NAME.search(col)) and not sample.empty and sample.str.match(TIME_VALUE).all()


def _sorted_by(df: pd.DataFrame, numeric: list[str]) -> str | None:
    """The number column the query ordered by (e.g. 'top 5 by units'), if any."""
    # If a column's values only go down (or only go up), the query almost
    # certainly sorted by it, so that's what the question was ranking by.
    # nunique() > 1 skips columns where every value is the same.
    for col in numeric:
        s = df[col].dropna()
        if s.nunique() > 1 and (s.is_monotonic_decreasing or s.is_monotonic_increasing):
            return col
    return None


def _pick_measure(numeric: list[str]) -> str:
    """Prefer revenue-type columns, then units, then the first number."""
    # Keys are checked in priority order; the first column containing the
    # highest-priority key wins.
    for key in ("net_revenue", "revenue", "sales", "pct", "rate", "units"):
        for col in numeric:
            if key in col.lower():
                return col
    return numeric[0]


def _number_format(col: str) -> str:
    """Format code for tooltips: percentages, dollars or plain numbers.

    These are d3-format codes (used by Altair/Vega): ".1f" = one decimal,
    "$,.0f" = dollar sign, thousands commas, no decimals.
    """
    c = col.lower()
    if "pct" in c or "rate" in c or "percent" in c:
        return ".1f"
    if any(k in c for k in ("revenue", "sales", "discount", "price", "amount")):
        return "$,.0f"
    return ",.0f"


def _axis_format(col: str) -> str:
    """Compact axis labels: $1.5M rather than $1,500,000."""
    fmt = _number_format(col)
    # "$~s" = dollar sign + SI prefix (k, M) with trailing zeros trimmed.
    return "$~s" if fmt.startswith("$") else fmt


def auto_chart(df: pd.DataFrame) -> alt.Chart | None:
    """Return an Altair chart for the result, or None if a table is clearer."""
    # A single row (or no rows) is a single answer: a chart adds nothing.
    if df is None or len(df) < 2:
        return None

    # Split columns into numbers (things to measure, excluding IDs) and text
    # (labels). Dates come back from SQLite as text, so they are in `text`.
    numeric = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c]) and not ID_NAME.search(c)]
    text = [c for c in df.columns if not pd.api.types.is_numeric_dtype(df[c])]
    if not numeric:
        return None
    measure = _pick_measure(numeric)
    # Hover tooltip showing up to the first 6 columns, nicely named and formatted.
    tooltip = [alt.Tooltip(c, title=_pretty(c), format=_number_format(c)) if c in numeric
               else alt.Tooltip(c, title=_pretty(c)) for c in df.columns[:6]]

    time_cols = [c for c in text if _is_time(df, c)]
    if time_cols:
        # ---------- Line chart over time ----------
        t = time_cols[0]
        # A second text column with 2-8 distinct values (e.g. department)
        # becomes one coloured line per value. More than 8 would be unreadable.
        groups = [c for c in text if c != t and 1 < df[c].nunique() <= 8]
        # Shared x/y settings for both the line and the dots on it.
        # ":O" = ordinal (ordered categories), ":Q" = quantitative (a number),
        # ":N" = nominal (unordered categories). Labels are tilted when there
        # are many periods so they don't overlap.
        base = alt.Chart(df).encode(
            x=alt.X(f"{t}:O", title=_pretty(t), axis=alt.Axis(labelAngle=0 if len(df[t].unique()) <= 8 else -45)),
            y=alt.Y(f"{measure}:Q", title=_pretty(measure), axis=alt.Axis(format=_axis_format(measure), grid=True, gridOpacity=0.3)),
            tooltip=tooltip,
        )
        if groups:
            color = alt.Color(f"{groups[0]}:N", title=_pretty(groups[0]),
                              scale=alt.Scale(range=CATEGORICAL), legend=alt.Legend(orient="top"))
            line = base.mark_line(strokeWidth=2).encode(color=color)
            points = base.mark_point(filled=True, size=60).encode(color=color)
        else:
            line = base.mark_line(strokeWidth=2, color=BRAND_COLOR)
            points = base.mark_point(filled=True, size=60, color=BRAND_COLOR)
        # "+" layers the dots on top of the line.
        return (line + points).properties(height=340)

    if text and len(df) <= 25:
        # ---------- Horizontal bar chart, largest first ----------
        # (Over 25 bars gets crowded, so longer results show the table only.)
        label = text[0]
        # Chart what the question ranked by, and keep the query's order
        measure = _sorted_by(df, numeric) or measure
        return (
            alt.Chart(df)
            .mark_bar(cornerRadiusEnd=4, height={"band": 0.7})
            .encode(
                # sort=None keeps the rows in the order the query returned them.
                y=alt.Y(f"{label}:N", title=None, sort=None, axis=alt.Axis(labelLimit=260)),
                x=alt.X(f"{measure}:Q", title=_pretty(measure), axis=alt.Axis(format=_axis_format(measure), gridOpacity=0.3)),
                # Negative values (e.g. a sales drop) are red, others navy.
                color=alt.condition(alt.datum[measure] < 0, alt.value("#e34948"), alt.value(BRAND_COLOR)),
                tooltip=tooltip,
            )
            # 40 pixels per bar, but never shorter than 220.
            .properties(height=max(220, 40 * len(df)))
        )

    # Neither shape fits (e.g. all numbers, or too many rows): table only.
    return None
