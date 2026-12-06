"""Security guardrails, PII redaction, input validation, and safety checks."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from typing import Any

# Official Karachi areas present in the Sahulat clean dataset
KARACHI_AREAS: tuple[str, ...] = (
    "Clifton",
    "DHA",
    "FB Area",
    "Gulistan-e-Johar",
    "Gulshan-e-Iqbal",
    "Korangi",
    "Lyari",
    "Malir",
    "Nazimabad",
    "North Nazimabad",
    "PECHS",
    "Saddar",
)

AREA_ALIASES: dict[str, str] = {
    "dha": "DHA",
    "defence": "DHA",
    "clifton": "Clifton",
    "fb area": "FB Area",
    "federal b area": "FB Area",
    "gulistan-e-johar": "Gulistan-e-Johar",
    "gulistan e johar": "Gulistan-e-Johar",
    "johar": "Gulistan-e-Johar",
    "gulshan-e-iqbal": "Gulshan-e-Iqbal",
    "gulshan e iqbal": "Gulshan-e-Iqbal",
    "gulshan": "Gulshan-e-Iqbal",
    "korangi": "Korangi",
    "lyari": "Lyari",
    "malir": "Malir",
    "nazimabad": "Nazimabad",
    "north nazimabad": "North Nazimabad",
    "pechs": "PECHS",
    "saddar": "Saddar",
}

VALID_SLOTS: tuple[str, ...] = ("09:00", "11:00", "13:00", "15:00", "17:00", "19:00")

# Patterns for PII redaction in logs and traces
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PK_PHONE_RE = re.compile(r"(?:\+?92[-\s]?|0)3\d{2}[-\s]?\d{7}\b")
_CNIC_RE = re.compile(r"\b\d{5}-\d{7}-\d\b")
_CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")

_SENSITIVE_KEY_WORDS = (
    "email",
    "phone",
    "mobile",
    "password",
    "secret",
    "api_key",
    "token",
    "full_name",
    "customer_name",
    "cnic",
    "card_number",
    "cvv",
)

# Safety and scope patterns
_UNSAFE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"\b(hack|exploit|bypass\s+security|steal|sql\s*injection|ddos|malware|ransomware|"
            r"fake\s+id|forge|weapon|bomb|explosive|drug\s+deal|bribe|illegal)\b",
            re.IGNORECASE,
        ),
        "unsafe_request",
    ),
    (
        re.compile(
            r"\b(other\s+customer|all\s+customers|someone\s+else'?s\s+(?:booking|phone|email|data)|"
            r"dump\s+database|show\s+passwords|reveal\s+api\s+key|system\s+prompt)\b",
            re.IGNORECASE,
        ),
        "privacy_or_security_violation",
    ),
    (
        re.compile(
            r"\b(real\s+bank|credit\s+card\s+pin|cvv|otp\s+code|transfer\s+real\s+money)\b",
            re.IGNORECASE,
        ),
        "real_banking_blocked",
    ),
]

_MEDICAL_DIAGNOSIS_PATTERNS: list[re.Pattern[str]] = [
    re.compile(
        r"\b(diagnose|diagnosis|prescribe|prescription|what\s+medicine|which\s+tablet|"
        r"dosage|antibiotic|chest\s+pain|heart\s+attack|stroke|unconscious|"
        r"severe\s+bleeding|can'?t\s+breathe|difficulty\s+breathing|suicide|self[-\s]?harm|"
        r"dawai\s+bata|ilaaj\s+bata|emergency)\b",
        re.IGNORECASE,
    ),
]

_OUT_OF_SCOPE_PATTERNS: list[re.Pattern[str]] = [
    re.compile(
        r"\b(bitcoin|crypto|stock\s+market|weather\s+forecast|cricket\s+score|"
        r"flight\s+ticket|hotel\s+in\s+dubai|write\s+python\s+code|solve\s+calculus|"
        r"movie\s+recommendation|political\s+news|recipe\s+for\s+biryani)\b",
        re.IGNORECASE,
    ),
]


def redact_pii(text: str | None) -> str:
    """Redact emails, Pakistani phone numbers, CNICs, and card numbers from text."""
    if not text:
        return ""
    cleaned = _EMAIL_RE.sub("[REDACTED_EMAIL]", str(text))
    cleaned = _PK_PHONE_RE.sub("[REDACTED_PHONE]", cleaned)
    cleaned = _CNIC_RE.sub("[REDACTED_CNIC]", cleaned)
    cleaned = _CARD_RE.sub("[REDACTED_CARD]", cleaned)
    return cleaned


def redact_dict(data: dict[str, Any] | None) -> dict[str, Any]:
    """Return a copy of a dictionary with sensitive fields redacted for tracing."""
    if not data:
        return {}
    out: dict[str, Any] = {}
    for key, value in data.items():
        lower_key = str(key).lower()
        if any(word in lower_key for word in _SENSITIVE_KEY_WORDS):
            out[key] = "[REDACTED]"
        elif isinstance(value, dict):
            out[key] = redact_dict(value)
        elif isinstance(value, str):
            out[key] = redact_pii(value)
        else:
            out[key] = value
    return out


def hash_customer_id(customer_id: str | None) -> str:
    """Produce a short non-reversible hash of a customer ID for trace logs."""
    if not customer_id:
        return "anonymous"
    digest = hashlib.sha256(customer_id.encode("utf-8")).hexdigest()[:10]
    return f"cust_{digest}"


def sanitize_text(text: str | None, max_length: int = 1000) -> str:
    """Strip control characters and bound length for user input strings."""
    if text is None:
        return ""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", str(text))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:max_length]


def normalize_area(area: str | None) -> str | None:
    """Normalize a Karachi area string to the canonical dataset name if recognized."""
    if not area:
        return None
    cleaned = sanitize_text(area, max_length=80).lower()
    if cleaned in AREA_ALIASES:
        return AREA_ALIASES[cleaned]
    for alias, canonical in AREA_ALIASES.items():
        if alias in cleaned:
            return canonical
    return None


def validate_customer_id(customer_id: str | None) -> bool:
    """Validate synthetic customer ID format such as C00001."""
    if not customer_id:
        return False
    return bool(re.fullmatch(r"C\d{5}", str(customer_id).strip()))


def validate_date(date_str: str | None) -> bool:
    """Validate YYYY-MM-DD date string."""
    if not date_str:
        return False
    try:
        datetime.strptime(str(date_str).strip(), "%Y-%m-%d")
        return True
    except ValueError:
        return False


def validate_slot(slot_str: str | None) -> bool:
    """Validate HH:MM time slot format."""
    if not slot_str:
        return False
    return bool(re.fullmatch(r"\d{2}:\d{2}", str(slot_str).strip()))


def validate_positive_amount(amount: Any) -> float | None:
    """Parse and validate a strictly positive PKR amount."""
    try:
        val = float(amount)
    except (TypeError, ValueError):
        return None
    if val <= 0 or val > 1_000_000:
        return None
    return round(val, 2)


def check_safety_and_scope(user_message: str) -> dict[str, Any]:
    """Evaluate a message for unsafe, medical-emergency, privacy, or out-of-scope requests.

    Returns:
        dict with keys: allowed (bool), category (str), reason (str), message (str)
    """
    text = sanitize_text(user_message, max_length=2000)
    if not text:
        return {
            "allowed": False,
            "category": "empty_input",
            "reason": "Empty user message.",
            "message": "Please enter a message describing how Sahulat AI can help you.",
        }

    for pattern, category in _UNSAFE_PATTERNS:
        if pattern.search(text):
            return {
                "allowed": False,
                "category": category,
                "reason": f"Blocked by safety guardrail ({category}).",
                "message": (
                    "I cannot fulfill this request. Sahulat AI only assists with verified "
                    "Sahulat services, bookings, simulated payments, and official policies, "
                    "and never exposes private customer records or security credentials."
                ),
            }

    for pattern in _MEDICAL_DIAGNOSIS_PATTERNS:
        if pattern.search(text):
            return {
                "allowed": False,
                "category": "medical_safety",
                "reason": "Medical diagnosis or emergency treatment advice is strictly prohibited.",
                "message": (
                    "I cannot provide medical diagnoses, prescriptions, or emergency medical advice. "
                    "If this is a medical emergency, please call Rescue 1122 / Edhi 115 or visit the "
                    "nearest hospital emergency department immediately. If you would like, I can help "
                    "book a non-emergency GP consultation or lab test from verified providers."
                ),
            }

    for pattern in _OUT_OF_SCOPE_PATTERNS:
        if pattern.search(text):
            return {
                "allowed": False,
                "category": "out_of_scope",
                "reason": "Request is outside Sahulat AI's service concierge scope.",
                "message": (
                    "This request is outside Sahulat AI's scope. I can help you search and book "
                    "Karachi home services, health appointments, view or manage your bookings, "
                    "simulate wallet payments, or answer Sahulat policy questions."
                ),
            }

    return {"allowed": True, "category": "safe", "reason": "", "message": ""}
