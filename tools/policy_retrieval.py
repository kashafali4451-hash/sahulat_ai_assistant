"""Policy FAQ retrieval (grounded in sahulat_policies_faq.md) and support ticket creation."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from database.db import get_connection
from database.models import ToolResult
from utils.data_loader import load_policy_sections
from utils.security import sanitize_text, validate_customer_id

_POLICY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Refunds": (
        "refund",
        "wapas",
        "money back",
        "no-show",
        "no show",
        "incomplete",
        "did not arrive",
        "nahi aya",
        "nahi aaya",
        "working days",
    ),
    "Cancellations & rescheduling": (
        "cancel",
        "reschedule",
        "postpone",
        "late fee",
        "2 hours",
        "200",
        "karni hai",
        "badalna",
        "time change",
    ),
    "Pricing": (
        "price",
        "pricing",
        "quote",
        "overcharge",
        "overcharged",
        "rate",
        "charges",
        "zyada paise",
        "cost",
        "range",
    ),
    "Payments": (
        "payment",
        "pay",
        "raast",
        "jazzcash",
        "easypaisa",
        "card",
        "wallet",
        "cash",
        "deduct",
        "deducted",
        "auto-reversed",
        "failed",
        "kat gaye",
        "cut",
    ),
    "Safety": (
        "safety",
        "verified",
        "id check",
        "female",
        "lady",
        "harassment",
        "unsafe",
        "misbehave",
        "threat",
    ),
    "Support hours & escalation": (
        "support",
        "hours",
        "human",
        "escalate",
        "escalation",
        "complaint",
        "helpline",
        "agent",
        "urgent",
    ),
}

_URGENT_SAFETY_RE = re.compile(
    r"\b(unsafe|harass|harassment|threat|assault|emergency|abuse|misbehave|violence|danger|stolen)\b",
    re.IGNORECASE,
)


def retrieve_policy(
    query: str,
    top_k: int = 3,
    data_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Retrieve authoritative policy sections from sahulat_policies_faq.md."""
    cleaned = sanitize_text(query, max_length=400).lower()
    if not cleaned:
        return ToolResult(
            success=False,
            status="invalid_query",
            message="Please enter a policy question.",
            data={"sections": []},
            error="empty_query",
        ).model_dump()

    sections = load_policy_sections(data_dir)
    scored: list[tuple[int, dict[str, Any]]] = []

    tokens = set(re.findall(r"[a-z0-9-]+", cleaned))
    for sec in sections:
        score = 0
        title = sec["section"]
        body_lower = sec["text"].lower()

        for kw in _POLICY_KEYWORDS.get(title, ()):
            if kw in cleaned:
                score += 4

        for tok in tokens:
            if len(tok) >= 3 and (tok in body_lower or tok in title.lower()):
                score += 2

        if score > 0:
            scored.append((score, sec))

    scored.sort(key=lambda item: item[0], reverse=True)
    matched = [item[1] for item in scored[:top_k]]

    if not matched:
        return ToolResult(
            success=True,
            status="fallback_all_policies",
            message="No exact section keyword matched; returning full official FAQ sections.",
            data={"sections": sections, "source": "sahulat_policies_faq.md"},
        ).model_dump()

    return ToolResult(
        success=True,
        status="ok",
        message=f"Retrieved {len(matched)} authoritative policy section(s) from sahulat_policies_faq.md.",
        data={"sections": matched, "source": "sahulat_policies_faq.md"},
    ).model_dump()


def create_support_ticket(
    customer_id: str,
    subject: str,
    description: str,
    category: str = "General",
    booking_id: str | None = None,
    urgent_safety: bool = False,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Create a persistent support ticket in SQLite, escalating urgent safety issues automatically."""
    if not validate_customer_id(customer_id):
        return ToolResult(
            success=False,
            status="invalid_customer",
            message="Valid customer ID is required.",
            error="invalid_customer_id",
        ).model_dump()

    clean_subject = sanitize_text(subject, max_length=120)
    clean_desc = sanitize_text(description, max_length=800)
    if not clean_subject or not clean_desc:
        return ToolResult(
            success=False,
            status="invalid_input",
            message="Both ticket subject and description are required.",
            error="missing_ticket_details",
        ).model_dump()

    is_urgent = bool(
        urgent_safety or _URGENT_SAFETY_RE.search(f"{clean_subject} {clean_desc}")
    )
    priority = "URGENT" if is_urgent else "NORMAL"
    escalated = 1 if is_urgent else 0
    status = "Escalated to Human Support" if is_urgent else "Open"
    bid = sanitize_text(booking_id, 20).upper() if booking_id else None

    with get_connection(db_path) as conn:
        if bid:
            b_row = conn.execute(
                "SELECT customer_id FROM bookings WHERE UPPER(booking_id) = ?", (bid,)
            ).fetchone()
            if not b_row:
                return ToolResult(
                    success=False,
                    status="not_found",
                    message=f"Booking {bid} was not found.",
                    error="booking_not_found",
                ).model_dump()
            if b_row["customer_id"] != customer_id:
                return ToolResult(
                    success=False,
                    status="unauthorized",
                    message="Access denied: cannot attach another customer's booking to your ticket.",
                    error="unauthorized_booking_access",
                ).model_dump()

        ticket_id = f"TKT-{uuid.uuid4().hex[:8].upper()}"
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            """
            INSERT INTO support_tickets (
                ticket_id, customer_id, booking_id, category, priority,
                subject, description, status, escalated_to_human, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ticket_id,
                customer_id,
                bid,
                sanitize_text(category, 60) or "General",
                priority,
                clean_subject,
                clean_desc,
                status,
                escalated,
                now,
                now,
            ),
        )

    msg = (
        f"Urgent safety ticket {ticket_id} created and escalated immediately to human support."
        if is_urgent
        else f"Support ticket {ticket_id} created (Human support hours: 9am-9pm)."
    )
    return ToolResult(
        success=True,
        status="escalated" if is_urgent else "created",
        message=msg,
        data={
            "ticket_id": ticket_id,
            "priority": priority,
            "escalated_to_human": is_urgent,
            "status": status,
            "booking_id": bid,
        },
    ).model_dump()
