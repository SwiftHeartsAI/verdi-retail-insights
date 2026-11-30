"""
Automatic chart selection.

Looks at the shape of the result and picks the simplest useful chart:
  * a time column (month/date/week) plus numbers  -> line chart
    (one line per group if there is also a short text column, e.g. department)
  * one text column plus a number                 -> horizontal bar chart, sorted
  * anything else (single value, wide tables)     -> no chart, table only
"""

from __future__ import annotations

import re

import altair as alt
import pandas as pd

BRAND_COLOR = "#1b7f5f"  # Verdi green, used for single-series charts
# Validated colourblind-friendly categorical order (fixed, never cycled)
CATEGORICAL = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]

TIME_NAME = re.compile(r"(^|_)(month|date|day|week|quarter|year|period)($|_)", re.IGNORECASE)
TIME_VALUE = re.compile(r"^\d{4}(-\d{2})?(-\d{2})?$|^\d{4}-?Q\d$")
# Columns that are identifiers, not measures worth charting
ID_NAME = re.compile(r"(^|_)id$", re.IGNORECASE)


def _pretty(col: str) -> str:
    """net_revenue -> Net revenue, pct_change -> Change (%)"""
    c = col.lower()
    if c.startswith("pct_"):
        c = c[4:] + " (%)"
    elif c.endswith("_pct"):
        c = c[:-4] + " (%)"
    return c.replace("_", " ").strip().capitalize()


def _is_time(df: pd.DataFrame, col: str) -> bool:
    sample = df[col].dropna().astype(str).head(20)
    return bool(TIME_NAME.search(col)) and not sample.empty and sample.str.match(TIME_VALUE).all()


def _sorted_by(df: pd.DataFrame, numeric: list[str]) -> str | None:
    """The number column the query ordered by (e.g. 'top 5 by units'), if any."""
    for col in numeric:
        s = df[col].dropna()
        if s.nunique() > 1 and (s.is_monotonic_decreasing or s.is_monotonic_increasing):
            return col
    return None


def _pick_measure(numeric: list[str]) -> str:
    """Prefer revenue-type columns, then units, then the first number."""
    for key in ("net_revenue", "revenue", "sales", "pct", "rate", "units"):
        for col in numeric:
            if key in col.lower():
                return col
    return numeric[0]


def _number_format(col: str) -> str:
    c = col.lower()
    if "pct" in c or "rate" in c or "percent" in c:
        return ".1f"
    if any(k in c for k in ("revenue", "sales", "discount", "price", "amount")):
        return "$,.0f"
    return ",.0f"


def _axis_format(col: str) -> str:
    """Compact axis labels: $1.5M rather than $1,500,000."""
    fmt = _number_format(col)
    return "$~s" if fmt.startswith("$") else fmt


def auto_chart(df: pd.DataFrame) -> alt.Chart | None:
    """Return an Altair chart for the result, or None if a table is clearer."""
    if df is None or len(df) < 2:
        return None

    numeric = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c]) and not ID_NAME.search(c)]
    text = [c for c in df.columns if not pd.api.types.is_numeric_dtype(df[c])]
    if not numeric:
        return None
    measure = _pick_measure(numeric)
    tooltip = [alt.Tooltip(c, title=_pretty(c), format=_number_format(c)) if c in numeric
               else alt.Tooltip(c, title=_pretty(c)) for c in df.columns[:6]]

    time_cols = [c for c in text if _is_time(df, c)]
    if time_cols:
        # ---------- Line chart over time ----------
        t = time_cols[0]
        groups = [c for c in text if c != t and 1 < df[c].nunique() <= 8]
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
        return (line + points).properties(height=340)

    if text and len(df) <= 25:
        # ---------- Horizontal bar chart, largest first ----------
        label = text[0]
        # Chart what the question ranked by, and keep the query's order
        measure = _sorted_by(df, numeric) or measure
        return (
            alt.Chart(df)
            .mark_bar(cornerRadiusEnd=4, height={"band": 0.7})
            .encode(
                y=alt.Y(f"{label}:N", title=None, sort=None, axis=alt.Axis(labelLimit=260)),
                x=alt.X(f"{measure}:Q", title=_pretty(measure), axis=alt.Axis(format=_axis_format(measure), gridOpacity=0.3)),
                color=alt.condition(alt.datum[measure] < 0, alt.value("#e34948"), alt.value(BRAND_COLOR)),
                tooltip=tooltip,
            )
            .properties(height=max(220, 40 * len(df)))
        )

    return None
