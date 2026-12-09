"""Shared Streamlit controls, database access, and chart styling."""

from contextlib import contextmanager
from datetime import timedelta

import pandas as pd
import streamlit as st
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app import queries
from src.db import get_engine
from src.simulate import params as simulation

CACHE_TTL_SECONDS = 300
DEFAULT_WEEKS = 8
FOOTER = "Simulated data - not real transactions"
TEAL = "#007f74"
NAVY = "#163451"
AMBER = "#b7551a"

STYLE = """
<style>
[data-testid="stMainBlockContainer"] {padding-top: 2.4rem; max-width: 1340px;}
[data-testid="stMetric"] {background: #f4faf8; border-color: #d9e9e5; border-radius: 10px; padding: 13px 16px;}
[data-testid="stMetricLabel"] {color: #274c55;} [data-testid="stMetricValue"] {color: #163451;}
div[data-testid="stSidebar"] {border-right: 1px solid #dce8e6;}
.fin-footer {border-top: 1px solid #dce8e6; padding: 15px 0; margin-top: 36px; color: #486474; font-size: .86rem;}
</style>
"""


@st.cache_resource
def engine():
    return get_engine()


@st.cache_data(ttl=CACHE_TTL_SECONDS, max_entries=160, show_spinner="Reading PostgreSQL…")
def query(statement, **params):
    with engine().connect() as connection:
        return pd.read_sql_query(text(statement), connection, params=params)


def previous_period(start, end):
    length = end - start + timedelta(days=1)
    return start - length, start - timedelta(days=1)


def default_period(first, last):
    complete = last - timedelta(days=1)
    sunday = complete - timedelta(days=(complete.weekday() + 1) % 7)
    if sunday < first:
        return first, last
    return max(first, sunday - timedelta(weeks=DEFAULT_WEEKS) + timedelta(days=1)), sunday


def selected_dates(page_key):
    bounds = query(queries.BOUNDS)
    if bounds.empty or pd.isna(bounds.iloc[0]["first_date"]):
        st.info("No observation dates are available in PostgreSQL.")
        return None

    first, last = bounds.iloc[0][["first_date", "last_date"]]
    saved = st.session_state.get("report_dates", default_period(first, last))
    if not (first <= saved[0] <= saved[1] <= last):
        saved = default_period(first, last)
    selected = st.sidebar.date_input(
        "Reporting date range", value=saved, min_value=first, max_value=last, key=f"dates_{page_key}",
        format="YYYY-MM-DD", help="Dates use India Standard Time and both endpoints are included.",
    )
    st.sidebar.caption("India Standard Time")
    if not isinstance(selected, tuple) or len(selected) != 2:
        st.info("Choose both a start and an end date.")
        return None
    st.session_state["report_dates"] = selected
    return {"start": selected[0], "end": selected[1]}


@contextmanager
def page(title, page_key, description):
    st.set_page_config(page_title=f"{title} · FINAA", layout="wide")
    st.markdown(STYLE, unsafe_allow_html=True)
    st.title(title)
    st.caption(description)
    problem = "The dashboard could not read PostgreSQL. Confirm the database and analytics views are available."
    try:
        dates = selected_dates(page_key)
    except SQLAlchemyError:
        st.error(problem)
        dates = None
    try:
        yield dates
    except SQLAlchemyError:
        st.error(problem)
    finally:
        st.markdown(f'<div class="fin-footer">{FOOTER}</div>', unsafe_allow_html=True)


def chart(fig, key, height=360):
    fig.update_layout(
        template="plotly_white", height=height, margin=dict(l=20, r=24, t=12, b=24),
        font_color=NAVY, hoverlabel=dict(bgcolor="white", font_color=NAVY),
    )
    st.plotly_chart(fig, width="stretch", key=key, config={"displaylogo": False})


def percent(value, digits=2):
    return f"{value:.{digits}%}" if pd.notna(value) else "—"


def pp(value, digits=2):
    return f"{value * 100:+.{digits}f} pp" if pd.notna(value) else "—"


def experiment_rows(dates):
    return query(
        queries.EXPERIMENTS, **dates, pin_id=simulation.EXPERIMENT_IDS[simulation.PIN_EXPERIMENT],
        retry_id=simulation.EXPERIMENT_IDS[simulation.RETRY_EXPERIMENT],
        pin_hours=168, retry_minutes=max(simulation.RETRY_DELAY_MINUTES),
    )


def readable(value):
    return value.replace("_", " ")
