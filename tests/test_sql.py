"""Integration checks for the analytical SQL against the loaded raw tables."""

from contextlib import closing
from itertools import groupby

import pytest
from psycopg2.extras import RealDictCursor

from src.analysis.export_funnel_cohort import read_queries
from src.db import get_engine


@pytest.fixture(scope="module")
def results():
    names = ("onboarding_funnel", "weekly_cohort_retention", "kyc_dropoff", "payment_funnel")
    queries = read_queries()
    engine = get_engine()
    try:
        with closing(engine.raw_connection()) as connection, connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            results = {}
            for name in names:
                cursor.execute(queries[name])
                results[name] = cursor.fetchall()
            return results
    finally:
        engine.dispose()


def assert_ordered_funnel(rows):
    assert rows
    assert [row["stage_no"] for row in rows] == list(range(1, len(rows) + 1))
    assert rows[0]["reached"] > 0 and rows[0]["previous_reached"] is None
    for previous, current in zip(rows, rows[1:]):
        assert 0 <= current["reached"] <= previous["reached"]
        assert current["previous_reached"] == previous["reached"]
        assert current["dropoff_count"] == previous["reached"] - current["reached"]


def test_onboarding_steps_are_monotonic_in_all_segments(results):
    def segment(row):
        return row["segment_scope"], row["acquisition_channel"], row["device_os"]

    rows = results["onboarding_funnel"]
    assert {row["segment_scope"] for row in rows} == {
        "overall", "acquisition_channel", "device_os", "channel_and_os",
    }
    for _, steps in groupby(rows, key=segment):
        assert_ordered_funnel(list(steps))


def test_payment_steps_are_monotonic(results):
    assert_ordered_funnel(results["payment_funnel"])


def test_kyc_steps_are_monotonic_with_both_terminal_branches(results):
    stages = {row["step_name"]: row for row in results["kyc_dropoff"]}
    started, uploaded, submitted, approved, rejected = (
        stages[name]["reached_applications"] for name in
        ("kyc_started", "kyc_doc_uploaded", "kyc_submitted", "kyc_approved", "kyc_rejected")
    )
    assert started >= uploaded >= submitted >= approved + rejected >= 0
    assert stages["kyc_submitted"]["next_step_applications"] == approved + rejected


def test_retention_rates_and_week_zero(results):
    rows = results["weekly_cohort_retention"]
    assert rows
    for row in rows:
        assert 0 <= row["retained_users"] <= row["cohort_users"]
        assert 0 <= row["retention_rate"] <= 1
        assert (row["activity_week"] - row["cohort_week"]).days == 7 * row["week_offset"]

    for _, cells in groupby(rows, key=lambda row: row["cohort_week"]):
        cells = list(cells)
        baseline = cells[0]
        assert [row["week_offset"] for row in cells] == list(range(len(cells)))
        assert baseline["retention_rate"] == 1
        assert baseline["retained_users"] == baseline["cohort_users"]
