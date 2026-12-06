"""Simulated payment tool with explicit confirmation and session spending limit guardrails."""

from __future__ import annotations

import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from database.db import get_connection
from database.models import ToolResult
from utils.security import sanitize_text, validate_customer_id, validate_positive_amount

ACCEPTED_PAYMENT_METHODS: tuple[str, ...] = (
    "Raast",
    "JazzCash",
    "Easypaisa",
    "Card",
    "Sahulat Wallet",
    "Cash on Service",
)

_METHOD_ALIASES: dict[str, str] = {
    "raast": "Raast",
    "jazzcash": "JazzCash",
    "jazz cash": "JazzCash",
    "easypaisa": "Easypaisa",
    "easy paisa": "Easypaisa",
    "card": "Card",
    "debit card": "Card",
    "credit card": "Card",
    "sahulat wallet": "Sahulat Wallet",
    "wallet": "Sahulat Wallet",
    "cash on service": "Cash on Service",
    "cash": "Cash on Service",
}


def normalize_payment_method(method: str | None) -> str | None:
    """Normalize user payment method string to an official accepted method."""
    if not method:
        return "Sahulat Wallet"
    key = sanitize_text(method, 40).lower()
    return _METHOD_ALIASES.get(key)


def simulate_wallet_charge(
    customer_id: str,
    booking_id: str,
    amount_pkr: float,
    method: str = "Sahulat Wallet",
    confirmed: bool = False,
    session_id: str | None = None,
    spending_limit_pkr: float | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Simulate a Sahulat wallet/payment charge in SQLite (NEVER connects to real banking systems)."""
    if not validate_customer_id(customer_id):
        return ToolResult(
            success=False,
            status="invalid_customer",
            message="Valid customer ID is required.",
            error="invalid_customer_id",
        ).model_dump()

    bid = sanitize_text(booking_id, 20).upper()
    if not bid:
        return ToolResult(
            success=False,
            status="invalid_booking",
            message="Valid booking ID is required for payment simulation.",
            error="invalid_booking_id",
        ).model_dump()

    valid_amount = validate_positive_amount(amount_pkr)
    if valid_amount is None:
        return ToolResult(
            success=False,
            status="invalid_amount",
            message="Amount must be a positive PKR number.",
            error="invalid_amount",
        ).model_dump()

    canonical_method = normalize_payment_method(method)
    if not canonical_method:
        return ToolResult(
            success=False,
            status="unsupported_method",
            message=(
                f"Unsupported payment method '{sanitize_text(method, 30)}'. Accepted methods: "
                + ", ".join(ACCEPTED_PAYMENT_METHODS)
            ),
            error="unsupported_payment_method",
        ).model_dump()

    if not confirmed:
        return ToolResult(
            success=False,
            status="confirmation_required",
            message=(
                f"Explicit confirmation required before simulating {canonical_method} charge "
                f"of PKR {valid_amount:,.0f} for booking {bid}."
            ),
            data={
                "requires_confirmation": True,
                "simulated": True,
                "preview": {
                    "booking_id": bid,
                    "amount_pkr": valid_amount,
                    "method": canonical_method,
                },
            },
            error="confirmation_required",
        ).model_dump()

    with get_connection(db_path) as conn:
        booking = conn.execute(
            "SELECT booking_id, customer_id, status, quoted_price_pkr FROM bookings WHERE UPPER(booking_id) = ?",
            (bid,),
        ).fetchone()
        if not booking:
            return ToolResult(
                success=False,
                status="not_found",
                message=f"Booking {bid} was not found.",
                error="booking_not_found",
            ).model_dump()

        if booking["customer_id"] != customer_id:
            return ToolResult(
                success=False,
                status="unauthorized",
                message="Access denied: cannot process payment for another customer's booking.",
                error="unauthorized_payment_access",
            ).model_dump()

        if booking["status"] == "Cancelled":
            return ToolResult(
                success=False,
                status="booking_cancelled",
                message=f"Booking {bid} is cancelled; payment cannot be charged.",
                error="booking_cancelled",
            ).model_dump()

        # Check configurable per-session spending limit
        default_limit = float(os.getenv("SAHULAT_DEFAULT_SPENDING_LIMIT_PKR", "10000"))
        effective_limit = float(spending_limit_pkr) if spending_limit_pkr is not None else default_limit
        current_spent = 0.0

        if session_id:
            sess = conn.execute(
                "SELECT spending_limit_pkr, total_spent_pkr FROM conversation_sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if sess:
                if spending_limit_pkr is None:
                    effective_limit = float(sess["spending_limit_pkr"])
                current_spent = float(sess["total_spent_pkr"])

        if current_spent + valid_amount > effective_limit:
            return ToolResult(
                success=False,
                status="spending_limit_exceeded",
                message=(
                    f"Simulated charge blocked: PKR {valid_amount:,.0f} plus session spend "
                    f"PKR {current_spent:,.0f} exceeds the session spending limit of "
                    f"PKR {effective_limit:,.0f}."
                ),
                data={
                    "simulated": True,
                    "amount_pkr": valid_amount,
                    "current_spent_pkr": current_spent,
                    "spending_limit_pkr": effective_limit,
                },
                error="spending_limit_exceeded",
            ).model_dump()

        payment_id = f"SIM-{uuid.uuid4().hex[:8].upper()}"
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            """
            INSERT INTO payment_transactions (
                payment_id, booking_id, customer_id, session_id, method,
                amount_pkr, status, paid_at, is_flagged_fraud, confirmed_by_user, simulated, notes
            ) VALUES (?, ?, ?, ?, ?, ?, 'Completed', ?, 0, 1, 1, 'Simulated wallet/payment transaction')
            """,
            (payment_id, bid, customer_id, session_id, canonical_method, valid_amount, now),
        )
        if session_id:
            conn.execute(
                """
                UPDATE conversation_sessions
                SET total_spent_pkr = total_spent_pkr + ?, updated_at = ?
                WHERE session_id = ?
                """,
                (valid_amount, now, session_id),
            )

    return ToolResult(
        success=True,
        status="simulated_payment_completed",
        message=(
            f"[SIMULATED PAYMENT] Recorded {canonical_method} charge {payment_id} for "
            f"PKR {valid_amount:,.0f} on booking {bid}. (No real money charged.)"
        ),
        data={
            "simulated": True,
            "payment_id": payment_id,
            "booking_id": bid,
            "method": canonical_method,
            "amount_pkr": valid_amount,
            "paid_at": now,
            "remaining_session_limit_pkr": max(0.0, effective_limit - (current_spent + valid_amount)),
        },
    ).model_dump()
