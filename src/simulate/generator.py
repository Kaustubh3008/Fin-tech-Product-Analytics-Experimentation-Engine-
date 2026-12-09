"""Generate the six raw tables in bounded batches of installation histories."""

import csv
import json
import math
import random
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from . import params as p


COLUMNS = {
    "users": "user_id signup_date acquisition_channel city_tier device_os kyc_status is_experiment_eligible",
    "devices": "device_id user_id os os_version device_tier app_version",
    "events": "event_id user_id event_name event_ts session_id device_id properties",
    "transactions": "txn_id user_id txn_ts amount txn_type channel bank_code device_id status failure_reason latency_ms",
    "kyc_applications": "kyc_id user_id submitted_ts status rejection_reason doc_type",
    "experiment_assignments": "experiment_id user_id variant assigned_ts",
}
TABLES = tuple(COLUMNS)
START = datetime.combine(p.START_DATE, time.min, p.REPORTING_TZ).astimezone(timezone.utc)
END = datetime.combine(p.END_DATE, time.min, p.REPORTING_TZ).astimezone(timezone.utc)
DAYS_PER_WEEK = 7


@dataclass
class Account:
    user_id: str
    device_id: str
    os: str
    os_version: str
    tier: str
    bank: str | None = None
    retry_assigned: bool = False


class Simulator:
    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.rows = {table: [] for table in TABLES}

    def identifier(self):
        return str(UUID(int=self.rng.getrandbits(128), version=4))

    def weighted(self, weights):
        return self.rng.choices(tuple(weights), weights=tuple(weights.values()))[0]

    def chance(self, probability):
        return self.rng.random() < probability

    def local_time(self, day):
        hour = self.rng.choices(range(len(p.HOURLY_WEIGHTS)), weights=p.HOURLY_WEIGHTS)[0]
        clock = time(hour, self.rng.randrange(60), self.rng.randrange(60))
        return datetime.combine(day, clock, p.REPORTING_TZ).astimezone(timezone.utc)

    def delay(self, timestamp, step):
        return timestamp + timedelta(minutes=self.rng.randint(*p.FUNNEL_DELAY_MINUTES[step]))

    def step(self, timestamp, name, uplift=0):
        if not self.chance(p.FUNNEL_PROBABILITY[name] + uplift):
            return None
        candidate = self.delay(timestamp, name)
        return candidate if candidate < END else None

    def event(self, name, timestamp, session, account=None, **properties):
        self.rows["events"].append((
            self.identifier(), account.user_id if account else None, name, timestamp.isoformat(), session,
            account.device_id if account else None, json.dumps(properties, separators=(",", ":")),
        ))

    def assignment(self, experiment, account, timestamp):
        variant = self.weighted(p.EXPERIMENT_VARIANT_WEIGHTS)
        self.rows["experiment_assignments"].append((
            p.EXPERIMENT_IDS[experiment], account.user_id, variant, timestamp.isoformat(),
        ))
        return variant

    def install(self):
        day = p.START_DATE + timedelta(days=self.rng.randrange((p.END_DATE - p.START_DATE).days))
        installed = self.local_time(day)
        channel = self.weighted(p.ACQUISITION_WEIGHTS)
        os = self.weighted(p.DEVICE_OS_WEIGHTS)
        session = self.identifier()
        install_id = self.identifier()
        self.event("app_install", installed, session, install_id=install_id, acquisition_channel=channel, device_os=os)

        started = self.step(installed, "signup_started")
        if started is None:
            return False
        signup = {"install_id": install_id, "signup_attempt_id": self.identifier()}
        self.event("signup_started", started, session, **signup)
        verified = self.step(started, "otp_verified")
        if verified is None:
            return False
        self.event("otp_verified", verified, session, otp_channel=p.OTP_CHANNEL, **signup)
        completed = self.step(verified, "signup_completed")
        if completed is None:
            return False

        account = Account(self.identifier(), self.identifier(), os, self.weighted(p.OS_VERSION_WEIGHTS[os]),
                          self.weighted(p.DEVICE_TIER_WEIGHTS[os]))
        self.event("signup_completed", completed, session, account, **signup)
        self.rows["devices"].append((account.device_id, account.user_id, account.os, account.os_version, account.tier,
                                     self.weighted(p.APP_VERSION_WEIGHTS)))
        kyc_status, approved = self.kyc(account, completed)
        eligible, first_payment = self.bank_setup(account, approved)
        self.rows["users"].append((account.user_id, completed.date().isoformat(), channel,
                                   self.weighted(p.CITY_TIER_WEIGHTS), account.os, kyc_status, str(eligible).lower()))
        self.activity(account, completed, channel, first_payment)
        return True

    def kyc(self, account, signup):
        started = self.step(signup, "kyc_started")
        if started is None:
            return "not_started", None
        kyc_id, session = self.identifier(), self.identifier()
        self.event("kyc_started", started, session, account, kyc_id=kyc_id)
        status, submitted, doc_type, rejection, approved = "started", None, None, None, None
        uploaded = self.step(started, "kyc_doc_uploaded")
        if uploaded is not None:
            doc_type = self.weighted(p.DOC_TYPE_WEIGHTS)
            self.event("kyc_doc_uploaded", uploaded, session, account, kyc_id=kyc_id, doc_type=doc_type)
            submitted = self.step(uploaded, "kyc_submitted")
        if submitted is not None:
            status = "submitted"
            self.event("kyc_submitted", submitted, session, account, kyc_id=kyc_id, doc_type=doc_type)
            decision = self.delay(submitted, "kyc_decision")
            if decision < END:
                if self.chance(p.FUNNEL_PROBABILITY["kyc_approved"]):
                    status, approved = "approved", decision
                    self.event("kyc_approved", decision, session, account, kyc_id=kyc_id)
                else:
                    status, rejection = "rejected", self.weighted(p.KYC_REJECTION_WEIGHTS)
                    self.event("kyc_rejected", decision, session, account, kyc_id=kyc_id, rejection_reason=rejection)
        self.rows["kyc_applications"].append((kyc_id, account.user_id, submitted.isoformat() if submitted else None,
                                              status, rejection, doc_type))
        return status, approved

    def bank_setup(self, account, approved):
        linked = self.step(approved, "bank_account_linked") if approved else None
        if linked is None:
            return False, None
        account.bank = self.weighted(p.BANK_WEIGHTS)
        session = self.identifier()
        link = {"bank_link_id": self.identifier(), "bank_code": account.bank}
        self.event("bank_account_linked", linked, session, account, **link)
        eligible = self.chance(p.PIN_EXPERIMENT_ELIGIBILITY)
        treatment = eligible and self.assignment(p.PIN_EXPERIMENT, account, linked) == "treatment"
        pin = self.step(linked, "upi_pin_set", p.TREATMENT_PIN_UPLIFT if treatment else 0)
        if pin is None:
            return eligible, None
        self.event("upi_pin_set", pin, session, account, **link)
        first_payment = self.step(pin, "first_payment", p.TREATMENT_FIRST_PAYMENT_UPLIFT if treatment else 0)
        return eligible, first_payment

    def active_dates(self, signup, acquisition):
        cohort_date = signup.astimezone(p.REPORTING_TZ).date()
        initial, floor, decay = p.RETENTION[acquisition]
        offset = (p.END_DATE - cohort_date).days
        for start in range(0, offset, DAYS_PER_WEEK):
            probability = floor + (initial - floor) * math.exp(-decay * (start // DAYS_PER_WEEK))
            if not self.chance(probability):
                continue
            candidates = [cohort_date + timedelta(days=day) for day in range(start, min(start + DAYS_PER_WEEK, offset))]
            count = self.weighted(p.ACTIVE_DAYS_WEIGHTS)
            # Weighted sampling without replacement. Larger weights tend to produce smaller keys.
            sampled = sorted(candidates, key=lambda day: self.rng.expovariate(
                p.WEEKDAY_WEIGHTS[day.weekday()] * (p.SALARY_DAY_SESSION_WEIGHT if day.day in p.SALARY_DAYS else 1)
            ))[:count]
            yield from sorted(sampled)

    def engagement_action(self, opened, session, account):
        action = self.weighted(p.ACTION_WEIGHTS)
        timestamp = opened + timedelta(seconds=p.ACTION_DELAY_SECONDS)
        if timestamp >= END:
            return
        if action == "qr_scan":
            properties = {"qr_type": self.weighted(p.QR_TYPE_WEIGHTS)}
        elif action == "contact_search":
            properties = {"result_count": self.rng.randint(*p.CONTACT_RESULTS_RANGE)}
        elif action == "bill_pay_started":
            properties = {"bill_category": self.weighted(p.BILL_CATEGORY_WEIGHTS)}
        else:
            properties = {"reward_id": str(p.REWARD_ID)}
        self.event(action, timestamp, session, account, **properties)

    def activity(self, account, signup, acquisition, first_payment):
        attempts = []
        if first_payment is not None:
            attempts.append((first_payment, self.identifier(), self.weighted(p.TRANSACTION_TYPE_WEIGHTS)))
        for day in self.active_dates(signup, acquisition):
            opened = self.local_time(day)
            if opened < signup:
                continue
            session = self.identifier()
            self.event("app_open", opened, session, account, open_source=self.weighted(p.OPEN_SOURCE_WEIGHTS))
            if self.chance(p.ACTION_PROBABILITY):
                self.engagement_action(opened, session, account)
            if first_payment is None or opened <= first_payment:
                continue
            probability = p.SESSION_PAYMENT_PROBABILITY
            if day.day in p.SALARY_DAYS:
                probability = min(1, probability * p.SALARY_DAY_PAYMENT_MULTIPLIER)
            if self.chance(probability):
                attempt = opened + timedelta(seconds=p.PAYMENT_DELAY_SECONDS)
                if attempt < END:
                    attempts.append((attempt, session, self.weighted(p.TRANSACTION_TYPE_WEIGHTS)))
            if self.chance(p.SESSION_TOPUP_PROBABILITY):
                topup = opened + timedelta(seconds=p.TOPUP_DELAY_SECONDS)
                if topup < END:
                    attempts.append((topup, session, "topup"))

        for attempt, session, kind in sorted(attempts):
            failed_at, channel, amount = self.transaction(account, attempt, session, kind)
            if failed_at is None or kind == "topup" or account.retry_assigned:
                continue
            if failed_at + timedelta(minutes=max(p.RETRY_DELAY_MINUTES)) >= END:
                continue
            account.retry_assigned = True
            self.assignment(p.RETRY_EXPERIMENT, account, failed_at)
            if self.chance(p.RETRY_PROBABILITY):
                retry = failed_at + timedelta(minutes=self.rng.randint(*p.RETRY_DELAY_MINUTES))
                self.transaction(account, retry, self.identifier(), kind, retry_details=(channel, amount))

    def failure_reason(self, account, channel, timestamp):
        local_hour = timestamp.astimezone(p.REPORTING_TZ).hour
        peak = local_hour in p.PEAK_HOURS
        weights = p.FAILURE_WEIGHTS.copy()
        weights["bank_server_down"] *= p.BANK_OUTAGE_MULTIPLIER[account.bank]
        if peak and account.bank == p.PEAK_OUTAGE_BANK:
            weights["bank_server_down"] *= p.PEAK_BANK_OUTAGE_MULTIPLIER
        weights["timeout"] *= p.CHANNEL_TIMEOUT_MULTIPLIER[channel]
        if peak:
            weights["timeout"] *= p.PEAK_TIMEOUT_MULTIPLIER
        if account.os == "android":
            if account.tier == "low":
                weights["timeout"] *= p.LOW_TIER_ANDROID_TIMEOUT_MULTIPLIER
            if account.os_version in p.LEGACY_ANDROID_VERSIONS:
                weights["timeout"] *= p.LEGACY_ANDROID_TIMEOUT_MULTIPLIER

        draw = self.rng.random()
        for reason, weight in weights.items():
            draw -= weight
            if draw < 0:
                return reason
        return None

    def transaction(self, account, started, session, kind, retry_details=None):
        txn_id = self.identifier()
        topup = kind == "topup"
        if retry_details is None:
            channel = self.weighted(p.CHANNEL_WEIGHTS[kind])
            amount = self.rng.lognormvariate(math.log(p.AMOUNT_MEDIAN_INR[kind]), p.AMOUNT_LOG_SIGMA)
            amount = min(p.AMOUNT_MAX_INR, max(p.AMOUNT_MIN_INR, amount))
        else:
            channel, amount = retry_details
        self.event("wallet_topup_initiated" if topup else "payment_initiated", started, session, account, txn_id=txn_id)

        status, reason, latency, failed_at = "pending", None, None, None
        if not self.chance(p.PENDING_PROBABILITY):
            reason = self.failure_reason(account, channel, started)
            latency_group = "timeout" if reason == "timeout" else "failed" if reason else "success"
            duration = int(self.rng.lognormvariate(math.log(p.LATENCY_MEDIAN_MS[latency_group]), p.LATENCY_LOG_SIGMA))
            latency = max(p.LATENCY_MIN_MS, min(p.LATENCY_MAX_MS, duration))
            finished = started + timedelta(milliseconds=latency)
            if finished < END:
                status = "failed" if reason else "success"
                if topup:
                    if status == "success":
                        self.event("wallet_topup_success", finished, session, account, txn_id=txn_id)
                else:
                    authorized = not reason or (
                        reason in p.POST_AUTH_FAILURE_REASONS and self.chance(p.POST_AUTH_FAILURE_PROBABILITY)
                    )
                    if authorized:
                        auth_ts = started + timedelta(milliseconds=int(latency * p.AUTH_LATENCY_FRACTION))
                        self.event("payment_authorized", auth_ts, session, account, txn_id=txn_id)
                    if reason:
                        self.event("payment_failed", finished, session, account, txn_id=txn_id, failure_reason=reason)
                        failed_at = finished
                    else:
                        self.event("payment_success", finished, session, account, txn_id=txn_id)
            else:
                reason, latency = None, None

        self.rows["transactions"].append((
            txn_id, account.user_id, started.isoformat(), f"{amount:.2f}", kind, channel, account.bank,
            account.device_id, status, reason, latency,
        ))
        return failed_at, channel, amount

    def flush(self, writers, counts):
        for table, rows in self.rows.items():
            writers[table].writerows(rows)
            counts[table] += len(rows)
            rows.clear()


def generate(output_dir: Path, user_count=p.USER_COUNT, seed=p.SEED, chunk_users=p.CHUNK_USERS):
    """Write deterministic CSVs with bounded buffers and return the row counts."""
    if user_count < 1 or chunk_users < 1:
        raise ValueError("user_count and chunk_users must be positive")

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    counts = dict.fromkeys(TABLES, 0)
    simulator = Simulator(seed)
    with TemporaryDirectory(prefix=".simulation-", dir=output_dir) as staging:
        staging_dir = Path(staging)
        with ExitStack() as files:
            writers = {}
            for table, columns in COLUMNS.items():
                file = files.enter_context((staging_dir / f"{table}.csv").open("w", encoding="utf-8", newline=""))
                writer = csv.writer(file, lineterminator="\n")
                writer.writerow(columns.split())
                writers[table] = writer
            users = installs = 0
            while users < user_count:
                users += simulator.install()
                installs += 1
                if installs % chunk_users == 0:
                    simulator.flush(writers, counts)
            simulator.flush(writers, counts)
        for table in TABLES:
            (staging_dir / f"{table}.csv").replace(output_dir / f"{table}.csv")
    return counts
