"""Explicit scenario parameters for the synthetic UPI platform."""

from datetime import date, timedelta, timezone
from uuid import UUID, NAMESPACE_URL, uuid5

SEED = 42
USER_COUNT = 50_000
CHUNK_USERS = 250
START_DATE = date(2026, 5, 1)
END_DATE = date(2026, 11, 1)  # Exclusive, in the reporting time zone.
REPORTING_TZ = timezone(timedelta(hours=5, minutes=30), "IST")
MILLISECONDS_PER_SECOND = 1000

ACQUISITION_WEIGHTS = {"organic": 0.42, "referral": 0.24, "paid_search": 0.22, "paid_social": 0.12}
CITY_TIER_WEIGHTS = {"tier_1": 0.36, "tier_2": 0.40, "tier_3": 0.24}
DEVICE_OS_WEIGHTS = {"android": 0.86, "ios": 0.14}
DEVICE_TIER_WEIGHTS = {
    "android": {"low": 0.36, "mid": 0.49, "high": 0.15},
    "ios": {"mid": 0.26, "high": 0.74},
}
OS_VERSION_WEIGHTS = {
    "android": {"11": 0.07, "12": 0.12, "13": 0.20, "14": 0.31, "15": 0.30},
    "ios": {"16": 0.07, "17": 0.26, "18": 0.67},
}
APP_VERSION_WEIGHTS = {"4.1.0": 0.18, "4.2.0": 0.32, "4.3.0": 0.50}
BANK_WEIGHTS = {"bank_a": 0.28, "bank_b": 0.23, "bank_c": 0.21, "bank_d": 0.17, "bank_e": 0.11}

FUNNEL_PROBABILITY = {
    "signup_started": 0.87, "otp_verified": 0.90, "signup_completed": 0.95,
    "kyc_started": 0.87, "kyc_doc_uploaded": 0.69, "kyc_submitted": 0.94,
    "kyc_approved": 0.92, "bank_account_linked": 0.88, "upi_pin_set": 0.64,
    "first_payment": 0.80,
}
# Inclusive minute ranges from the immediately preceding successful step.
FUNNEL_DELAY_MINUTES = {
    "signup_started": (1, 45), "otp_verified": (1, 12), "signup_completed": (1, 8),
    "kyc_started": (15, 1440), "kyc_doc_uploaded": (4, 2160),
    "kyc_submitted": (2, 210), "kyc_decision": (10, 2880),
    "bank_account_linked": (10, 1440), "upi_pin_set": (60, 1800),
    "first_payment": (60, 2880),
}
DOC_TYPE_WEIGHTS = {"pan": 0.53, "driving_licence": 0.28, "passport": 0.19}
KYC_REJECTION_WEIGHTS = {"document_unreadable": 0.48, "details_mismatch": 0.39, "document_expired": 0.13}
OTP_CHANNEL = "sms"

# Weekly engagement probability = floor + (initial - floor) * exp(-decay * cohort_week).
RETENTION = {
    "referral": (0.91, 0.37, 0.096),
    "organic": (0.86, 0.30, 0.114),
    "paid_search": (0.80, 0.24, 0.133),
    "paid_social": (0.74, 0.17, 0.158),
}
ACTIVE_DAYS_WEIGHTS = {1: 0.34, 2: 0.38, 3: 0.21, 4: 0.07}
WEEKDAY_WEIGHTS = (1.02, 0.97, 1.00, 1.02, 1.16, 1.10, 0.82)  # Monday first.
SALARY_DAYS = frozenset({1, 2, 3, 28})
SALARY_DAY_SESSION_WEIGHT = 1.42
SALARY_DAY_PAYMENT_MULTIPLIER = 1.23
# Local hours from midnight to 23:00. Lunch and evening carry most of the mass.
HOURLY_WEIGHTS = (0.14, 0.08, 0.05, 0.04, 0.05, 0.11, 0.29, 0.51, 0.75, 0.83, 0.96, 1.18,
                  1.73, 1.82, 1.21, 0.98, 1.00, 1.15, 1.68, 2.17, 2.32, 1.76, 1.02, 0.52)
PEAK_HOURS = frozenset({12, 13, 18, 19, 20, 21})
ACTION_PROBABILITY = 0.54
ACTION_DELAY_SECONDS = 12
PAYMENT_DELAY_SECONDS = 34
TOPUP_DELAY_SECONDS = 65
OPEN_SOURCE_WEIGHTS = {"direct": 0.80, "notification": 0.14, "deeplink": 0.06}
ACTION_WEIGHTS = {"qr_scan": 0.34, "contact_search": 0.28, "bill_pay_started": 0.22, "reward_viewed": 0.16}
QR_TYPE_WEIGHTS = {"merchant": 0.79, "recipient": 0.21}
CONTACT_RESULTS_RANGE = (0, 9)
BILL_CATEGORY_WEIGHTS = {"mobile": 0.45, "electricity": 0.39, "broadband": 0.16}
REWARD_ID = UUID("3a8fe21d-a358-4f15-a1fb-f9186c0834ca")

SESSION_PAYMENT_PROBABILITY = 0.51
SESSION_TOPUP_PROBABILITY = 0.045
TRANSACTION_TYPE_WEIGHTS = {"p2p": 0.47, "merchant": 0.41, "bill_pay": 0.12}
CHANNEL_WEIGHTS = {
    "p2p": {"contact": 0.68, "upi_id": 0.26, "qr": 0.06},
    "merchant": {"qr": 0.76, "intent": 0.20, "upi_id": 0.04},
    "bill_pay": {"intent": 0.87, "upi_id": 0.13},
    "topup": {"intent": 0.90, None: 0.10},
}
AMOUNT_MEDIAN_INR = {"p2p": 450, "merchant": 225, "bill_pay": 780, "topup": 650}
AMOUNT_LOG_SIGMA = 0.85
AMOUNT_MIN_INR = 1.00
AMOUNT_MAX_INR = 25_000.00

# Each entry is an unconditional baseline probability per resolved attempt.
FAILURE_WEIGHTS = {
    "bank_server_down": 0.005, "insufficient_funds": 0.009, "wrong_upi_pin": 0.006,
    "timeout": 0.007, "daily_limit_exceeded": 0.003, "network_error": 0.004, "risk_declined": 0.002,
}
BANK_OUTAGE_MULTIPLIER = {"bank_a": 0.72, "bank_b": 0.90, "bank_c": 1.00, "bank_d": 1.28, "bank_e": 1.50}
PEAK_OUTAGE_BANK = "bank_e"
PEAK_BANK_OUTAGE_MULTIPLIER = 4.00
PEAK_TIMEOUT_MULTIPLIER = 1.72
LOW_TIER_ANDROID_TIMEOUT_MULTIPLIER = 1.85
LEGACY_ANDROID_VERSIONS = frozenset({"11", "12"})
LEGACY_ANDROID_TIMEOUT_MULTIPLIER = 1.28
CHANNEL_TIMEOUT_MULTIPLIER = {"qr": 1.02, "contact": 0.90, "upi_id": 1.04, "intent": 1.30, None: 1.00}
PENDING_PROBABILITY = 0.004
POST_AUTH_FAILURE_REASONS = frozenset({"bank_server_down", "timeout", "network_error"})
POST_AUTH_FAILURE_PROBABILITY = 0.38
AUTH_LATENCY_FRACTION = 0.45
LATENCY_MEDIAN_MS = {"success": 530, "failed": 1080, "timeout": 3600}
LATENCY_LOG_SIGMA = 0.48
LATENCY_MIN_MS = 5
LATENCY_MAX_MS = 30_000

PIN_EXPERIMENT = "exp_upi_pin_simplified_flow"
RETRY_EXPERIMENT = "exp_retry_on_failure_prompt"
EXPERIMENT_IDS = {name: str(uuid5(NAMESPACE_URL, f"finaa:{name}")) for name in (PIN_EXPERIMENT, RETRY_EXPERIMENT)}
EXPERIMENT_VARIANT_WEIGHTS = {"control": 0.50, "treatment": 0.50}
PIN_EXPERIMENT_ELIGIBILITY = 0.92  # Fraction of newly linked users randomized.
TREATMENT_PIN_UPLIFT = 0.04
TREATMENT_FIRST_PAYMENT_UPLIFT = 0.01  # Conditional on PIN completion.
RETRY_PROBABILITY = 0.31  # Both experiment arms.
RETRY_DELAY_MINUTES = (2, 16)
