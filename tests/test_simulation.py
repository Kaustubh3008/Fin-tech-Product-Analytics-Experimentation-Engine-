"""Validate generated CSVs without requiring a PostgreSQL server."""

import csv
import hashlib
import json
import os
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest

from src.simulate import params as p
from src.simulate.generator import COLUMNS, END, START, TABLES, generate


SAMPLE_USERS = 1200
DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "raw"
KYC_EVENTS = {
    "started": ("kyc_started",),
    "submitted": ("kyc_started", "kyc_doc_uploaded", "kyc_submitted"),
    "approved": ("kyc_started", "kyc_doc_uploaded", "kyc_submitted", "kyc_approved"),
    "rejected": ("kyc_started", "kyc_doc_uploaded", "kyc_submitted", "kyc_rejected"),
}
EVENT_PROPERTIES = {
    "app_install": ("install_id", "acquisition_channel", "device_os"),
    "signup_started": ("install_id", "signup_attempt_id"),
    "otp_verified": ("install_id", "signup_attempt_id", "otp_channel"),
    "signup_completed": ("install_id", "signup_attempt_id"),
    "kyc_started": ("kyc_id",),
    "kyc_doc_uploaded": ("kyc_id", "doc_type"),
    "kyc_submitted": ("kyc_id", "doc_type"),
    "kyc_approved": ("kyc_id",),
    "kyc_rejected": ("kyc_id", "rejection_reason"),
    "bank_account_linked": ("bank_link_id", "bank_code"),
    "upi_pin_set": ("bank_link_id", "bank_code"),
    "wallet_topup_initiated": ("txn_id",),
    "wallet_topup_success": ("txn_id",),
    "payment_initiated": ("txn_id",),
    "payment_authorized": ("txn_id",),
    "payment_success": ("txn_id",),
    "payment_failed": ("txn_id", "failure_reason"),
    "app_open": ("open_source",),
    "qr_scan": ("qr_type",),
    "contact_search": ("result_count",),
    "bill_pay_started": ("bill_category",),
    "reward_viewed": ("reward_id",),
}


@pytest.fixture(scope="module")
def dataset(tmp_path_factory):
    if os.environ.get("FINAA_VALIDATE_RAW") == "1":
        return DATA_DIR, p.USER_COUNT
    directory = tmp_path_factory.mktemp("sample")
    generate(directory, user_count=SAMPLE_USERS)
    return directory, SAMPLE_USERS


def read_rows(directory, table):
    with (directory / f"{table}.csv").open(encoding="utf-8", newline="") as file:
        rows = csv.DictReader(file)
        assert rows.fieldnames == COLUMNS[table].split()
        yield from rows


def index_rows(directory, table, key):
    indexed = {}
    for row in read_rows(directory, table):
        uid = row[key]
        assert uid not in indexed
        UUID(uid)
        indexed[uid] = row
    return indexed


def parse_ts(value):
    timestamp = datetime.fromisoformat(value)
    assert START <= timestamp < END
    return timestamp


def test_counts_foreign_keys_and_transactions(dataset):
    directory, expected_users = dataset
    users = index_rows(directory, "users", "user_id")
    devices = index_rows(directory, "devices", "device_id")
    txns = index_rows(directory, "transactions", "txn_id")
    kyc = index_rows(directory, "kyc_applications", "kyc_id")
    assert len(users) == len(devices) == expected_users
    assert {device["user_id"] for device in devices.values()} == users.keys()
    assert all(device["os"] == users[device["user_id"]]["device_os"] for device in devices.values())

    kyc_by_user = {}
    for row in kyc.values():
        assert row["user_id"] in users and row["user_id"] not in kyc_by_user
        kyc_by_user[row["user_id"]] = row["status"]
        assert row["status"] in KYC_EVENTS
    assert all(user["kyc_status"] == kyc_by_user.get(uid, "not_started") for uid, user in users.items())

    for txn in txns.values():
        assert txn["user_id"] == devices[txn["device_id"]]["user_id"]
        assert float(txn["amount"]) > 0
        assert txn["txn_type"] in p.CHANNEL_WEIGHTS
        assert (txn["channel"] or None) in p.CHANNEL_WEIGHTS[txn["txn_type"]]
        assert txn["bank_code"] in p.BANK_WEIGHTS
        assert txn["status"] in {"success", "failed", "pending"}
        if txn["status"] == "failed":
            assert txn["failure_reason"] in p.FAILURE_WEIGHTS
        else:
            assert txn["failure_reason"] == ""
        if txn["status"] == "pending":
            assert txn["latency_ms"] == ""
        else:
            assert p.LATENCY_MIN_MS <= int(txn["latency_ms"]) <= p.LATENCY_MAX_MS

    signup, linked, pin, first_txn = {}, {}, {}, {}
    install_times, attempt_events, kyc_events, txn_events = {}, {}, {}, {}
    first_failure, event_ids = {}, set()
    seen_names = Counter()
    for event in read_rows(directory, "events"):
        event_uuid = UUID(event["event_id"]).int
        assert event_uuid not in event_ids
        event_ids.add(event_uuid)
        name = event["event_name"]
        seen_names[name] += 1
        props = json.loads(event["properties"])
        assert all(key in props and props[key] is not None for key in EVENT_PROPERTIES[name])
        if name == "contact_search":
            assert isinstance(props["result_count"], int) and props["result_count"] >= 0
        uid, device_id = event["user_id"], event["device_id"]
        timestamp = parse_ts(event["event_ts"])
        assert event["session_id"]
        if uid:
            assert devices[device_id]["user_id"] == uid
        else:
            assert not device_id and name in {"app_install", "signup_started", "otp_verified"}

        if name == "app_install":
            install_times[props["install_id"]] = timestamp
        if "signup_attempt_id" in props:
            install_id = props["install_id"]
            assert install_times[install_id] < timestamp
            attempt_events.setdefault(props["signup_attempt_id"], []).append((name, timestamp, install_id))
        if name == "signup_completed":
            assert uid not in signup and timestamp.date().isoformat() == users[uid]["signup_date"]
            signup[uid] = timestamp
        if uid:
            assert timestamp >= signup[uid]
        if name == "bank_account_linked":
            linked[uid] = (timestamp, props)
        if name == "upi_pin_set":
            linked_at, link = linked[uid]
            assert linked_at < timestamp and props == link
            pin[uid] = timestamp

        if "kyc_id" in props:
            row = kyc[props["kyc_id"]]
            assert row["user_id"] == uid
            if "doc_type" in props:
                assert props["doc_type"] == row["doc_type"]
            if name == "kyc_submitted":
                assert row["submitted_ts"] == event["event_ts"]
            if name == "kyc_rejected":
                assert row["rejection_reason"] == props["rejection_reason"]
            kyc_events.setdefault(props["kyc_id"], []).append((name, timestamp))
        if "txn_id" in props:
            tid = props["txn_id"]
            txn = txns[tid]
            assert (txn["user_id"], txn["device_id"]) == (uid, device_id)
            assert timestamp > pin[uid] > signup[uid]
            if name.endswith("_initiated"):
                assert txn["txn_ts"] == event["event_ts"]
                if txn["txn_type"] != "topup":
                    first_txn[uid] = min(first_txn.get(uid, timestamp), timestamp)
            if name == "payment_failed":
                assert props["failure_reason"] == txn["failure_reason"]
                first_failure[uid] = min(first_failure.get(uid, timestamp), timestamp)
            txn_events.setdefault(tid, []).append((name, timestamp))

    assert seen_names.keys() == EVENT_PROPERTIES.keys()
    assert signup.keys() == users.keys()
    assert txn_events.keys() == txns.keys() and kyc_events.keys() == kyc.keys()
    assert len(install_times) > expected_users
    assert expected_users < len(kyc) + len(linked)
    assert expected_users < len(txns) < 25 * expected_users
    assert 5 * expected_users < len(event_ids) <= 3_000_000

    funnel = ("signup_started", "otp_verified", "signup_completed")
    for events in attempt_events.values():
        assert tuple(event[0] for event in events) == funnel[:len(events)]
        assert len({event[2] for event in events}) == 1
        assert all(before[1] < after[1] for before, after in zip(events, events[1:]))
    for kid, events in kyc_events.items():
        row = kyc[kid]
        expected = KYC_EVENTS[row["status"]]
        if row["status"] == "started" and row["doc_type"]:
            expected += ("kyc_doc_uploaded",)
        assert tuple(event[0] for event in events) == expected
        assert bool(row["submitted_ts"]) == (row["status"] != "started")
        assert bool(row["rejection_reason"]) == (row["status"] == "rejected")
        assert all(before[1] < after[1] for before, after in zip(events, events[1:]))
        if row["status"] == "approved" and row["user_id"] in linked:
            assert events[-1][1] < linked[row["user_id"]][0]

    for tid, events in txn_events.items():
        txn = txns[tid]
        names = tuple(event[0] for event in events)
        if txn["txn_type"] == "topup":
            expected = ("wallet_topup_initiated", "wallet_topup_success") if txn["status"] == "success" else ("wallet_topup_initiated",)
            assert names == expected
        elif txn["status"] == "success":
            assert names == ("payment_initiated", "payment_authorized", "payment_success")
        elif txn["status"] == "failed":
            assert names in {("payment_initiated", "payment_failed"),
                             ("payment_initiated", "payment_authorized", "payment_failed")}
        else:
            assert names == ("payment_initiated",)
        assert all(before[1] < after[1] for before, after in zip(events, events[1:]))
        if len(events) > 1:
            assert events[-1][1] - events[0][1] == timedelta(milliseconds=int(txn["latency_ms"]))

    assignments, variants = set(), Counter()
    pin_experiment, retry_experiment = (p.EXPERIMENT_IDS[name] for name in (p.PIN_EXPERIMENT, p.RETRY_EXPERIMENT))
    for row in read_rows(directory, "experiment_assignments"):
        xid, uid, variant = row["experiment_id"], row["user_id"], row["variant"]
        assert (xid, uid) not in assignments
        assignments.add((xid, uid))
        assert xid in {pin_experiment, retry_experiment} and variant in p.EXPERIMENT_VARIANT_WEIGHTS
        assigned = parse_ts(row["assigned_ts"])
        assert assigned >= signup[uid]
        if xid == pin_experiment:
            assert assigned == linked[uid][0] and users[uid]["is_experiment_eligible"] == "true"
            if uid in pin:
                assert assigned < pin[uid]
            if uid in first_txn:
                assert assigned < first_txn[uid]
        else:
            assert assigned == first_failure[uid]
        variants[xid, variant] += 1
    assert {uid for xid, uid in assignments if xid == pin_experiment} == {
        uid for uid, row in users.items() if row["is_experiment_eligible"] == "true"
    }
    for xid in (pin_experiment, retry_experiment):
        control, treatment = (variants[xid, arm] for arm in ("control", "treatment"))
        assert 0.40 <= treatment / (control + treatment) <= 0.60


def test_failure_rate_and_injected_patterns(dataset):
    directory, expected_users = dataset
    statuses = Counter()
    bank_e = Counter()
    android = Counter()
    devices = index_rows(directory, "devices", "device_id")
    for row in read_rows(directory, "transactions"):
        statuses[row["status"]] += 1
        if row["status"] == "pending":
            continue
        hour = parse_ts(row["txn_ts"]).astimezone(p.REPORTING_TZ).hour
        if row["bank_code"] == p.PEAK_OUTAGE_BANK:
            peak = hour in p.PEAK_HOURS
            bank_e[peak, "resolved"] += 1
            bank_e[peak, "outage"] += row["failure_reason"] == "bank_server_down"
        device = devices[row["device_id"]]
        if device["os"] == "android":
            low = device["device_tier"] == "low"
            android[low, "resolved"] += 1
            android[low, "timeout"] += row["failure_reason"] == "timeout"
    resolved = statuses["failed"] + statuses["success"]
    assert 0.02 <= statuses["failed"] / resolved <= 0.06
    if expected_users == p.USER_COUNT:
        assert bank_e[True, "outage"] / bank_e[True, "resolved"] > bank_e[False, "outage"] / bank_e[False, "resolved"]
        assert android[True, "timeout"] / android[True, "resolved"] > android[False, "timeout"] / android[False, "resolved"]


def test_same_seed_reproducible_across_chunk_sizes(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    args = {"user_count": 150, "seed": p.SEED}
    assert generate(first, chunk_users=13, **args) == generate(second, chunk_users=71, **args)
    for table in TABLES:
        with (first / f"{table}.csv").open("rb") as left, (second / f"{table}.csv").open("rb") as right:
            assert hashlib.file_digest(left, "sha256").digest() == hashlib.file_digest(right, "sha256").digest()
