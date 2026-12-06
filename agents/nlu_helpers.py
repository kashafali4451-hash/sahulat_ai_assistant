"""Shared bilingual entity extraction helpers for Sahulat AI agents."""

from __future__ import annotations

import re
from typing import Any

from utils.security import AREA_ALIASES, normalize_area

_ROMAN_URDU_MARKERS = (
    "mujhe",
    "chahiye",
    "karwana",
    "karna",
    "karni",
    "mera",
    "meri",
    "haan",
    "nahi",
    "paise",
    "mein",
    "hai",
    "ho gaya",
    "lekin",
    "wapas",
    "batao",
    "bataein",
    "kar dein",
)

_BOOKING_KEYWORDS = (
    "book",
    "booking",
    "karwana",
    "karwa",
    "hire",
    "schedule",
    "appointment",
    "reserve",
    "chahiye",
)

_CONFIRM_KEYWORDS = (
    "yes",
    "confirm",
    "confirmed",
    "proceed",
    "haan",
    "han",
    "ji haan",
    "book it",
    "book kar",
    "kar dein",
    "kar do",
    "go ahead",
    "approved",
)

_REJECT_KEYWORDS = (
    "no",
    "nahi",
    "mat",
    "cancel that",
    "don't",
    "do not",
    "abort",
    "stop",
)


def detect_language(text: str) -> str:
    """Detect whether user text is Roman Urdu or English."""
    lower = text.lower()
    hits = sum(1 for marker in _ROMAN_URDU_MARKERS if re.search(rf"\b{re.escape(marker)}\b", lower))
    return "Roman Urdu" if hits >= 1 else "English"


def is_confirmation_message(text: str) -> bool:
    """Return True if the user message explicitly confirms a pending action."""
    lower = text.strip().lower()
    for kw in _CONFIRM_KEYWORDS:
        if re.search(rf"\b{re.escape(kw)}\b", lower):
            return True
    return False


def is_rejection_message(text: str) -> bool:
    """Return True if the user message explicitly declines a pending action."""
    lower = text.strip().lower()
    for kw in _REJECT_KEYWORDS:
        if re.search(rf"\b{re.escape(kw)}\b", lower):
            return True
    return False


def wants_to_book(text: str) -> bool:
    """Return True if the user intends to create a booking (not just browse)."""
    lower = text.lower()
    return any(re.search(rf"\b{re.escape(kw)}\b", lower) for kw in _BOOKING_KEYWORDS)


def extract_entities(text: str) -> dict[str, Any]:
    """Extract Karachi area, date, time slot, booking_id, provider_id, and PKR amount."""
    lower = text.lower()

    area: str | None = None
    for alias in sorted(AREA_ALIASES.keys(), key=len, reverse=True):
        if re.search(rf"\b{re.escape(alias)}\b", lower):
            area = normalize_area(alias)
            break

    date_match = re.search(r"\b(202\d-\d{2}-\d{2})\b", text)
    date_val = date_match.group(1) if date_match else None

    slot_match = re.search(r"\b(09:00|11:00|13:00|15:00|17:00|19:00|\d{2}:\d{2})\b", text)
    slot_val = slot_match.group(1) if slot_match else None
    if not slot_val:
        ampm = re.search(r"\b(\d{1,2})\s*(am|pm)\b", lower)
        if ampm:
            hr = int(ampm.group(1))
            mer = ampm.group(2)
            if mer == "pm" and hr < 12:
                hr += 12
            elif mer == "am" and hr == 12:
                hr = 0
            slot_val = f"{hr:02d}:00"

    booking_match = re.search(r"\b(B\d{6})\b", text, re.IGNORECASE)
    booking_id = booking_match.group(1).upper() if booking_match else None

    provider_match = re.search(r"\b(P\d{4})\b", text, re.IGNORECASE)
    provider_id = provider_match.group(1).upper() if provider_match else None

    amount_match = re.search(r"(?:pkr|rs\.?|amount)\s*[:=]?\s*(\d+(?:\.\d+)?)", lower)
    if not amount_match:
        amount_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:pkr|rupees|rs)\b", lower)
    amount_pkr = float(amount_match.group(1)) if amount_match else None

    method = None
    for m_kw, m_name in (
        ("raast", "Raast"),
        ("jazzcash", "JazzCash"),
        ("jazz cash", "JazzCash"),
        ("easypaisa", "Easypaisa"),
        ("easy paisa", "Easypaisa"),
        ("card", "Card"),
        ("wallet", "Sahulat Wallet"),
        ("cash", "Cash on Service"),
    ):
        if m_kw in lower:
            method = m_name
            break

    return {
        "area": area,
        "date": date_val,
        "slot": slot_val,
        "booking_id": booking_id,
        "provider_id": provider_id,
        "amount_pkr": amount_pkr,
        "payment_method": method,
        "language": detect_language(text),
    }
