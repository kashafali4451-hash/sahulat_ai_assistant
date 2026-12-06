"""Automated tests for simulated wallet payments and spending limit guardrails."""

from __future__ import annotations

from pathlib import Path

from database.db import get_or_create_session
from tools.availability import check_availability
from tools.booking import create_booking
from tools.payments import simulate_wallet_charge


def test_payment_confirmation_and_spending_limit(seeded_db: Path) -> None:
    s = check_availability(service_query="Plumber", area="PECHS", limit=1, db_path=seeded_db)["data"]["slots"][0]
    created = create_booking(
        customer_id="C00005",
        provider_id=s["provider_id"],
        service_id=s["service_id"],
        area="PECHS",
        scheduled_for=s["date"],
        slot=s["slot"],
        quoted_price_pkr=1500.0,
        confirmed=True,
        db_path=seeded_db,
    )
    bid = created["data"]["booking"]["booking_id"]
    sess_id = "TEST-PAY-SESSION"
    get_or_create_session(session_id=sess_id, customer_id="C00005", spending_limit_pkr=3000.0, db_path=seeded_db)

    # Unconfirmed blocked
    unconf = simulate_wallet_charge(
        customer_id="C00005",
        booking_id=bid,
        amount_pkr=1500.0,
        method="JazzCash",
        confirmed=False,
        session_id=sess_id,
        db_path=seeded_db,
    )
    assert unconf["success"] is False
    assert unconf["status"] == "confirmation_required"

    # Confirmed within limit succeeds
    ok = simulate_wallet_charge(
        customer_id="C00005",
        booking_id=bid,
        amount_pkr=1500.0,
        method="JazzCash",
        confirmed=True,
        session_id=sess_id,
        db_path=seeded_db,
    )
    assert ok["success"] is True
    assert ok["data"]["simulated"] is True
    assert ok["data"]["remaining_session_limit_pkr"] == 1500.0

    # Second charge exceeding remaining session limit is blocked
    over = simulate_wallet_charge(
        customer_id="C00005",
        booking_id=bid,
        amount_pkr=2000.0,
        method="Sahulat Wallet",
        confirmed=True,
        session_id=sess_id,
        db_path=seeded_db,
    )
    assert over["success"] is False
    assert over["status"] == "spending_limit_exceeded"


def test_unauthorized_payment_blocked(seeded_db: Path) -> None:
    s = check_availability(service_query="Electrician", area="Malir", limit=1, db_path=seeded_db)["data"]["slots"][0]
    bid = create_booking(
        customer_id="C00001",
        provider_id=s["provider_id"],
        service_id=s["service_id"],
        area="Malir",
        scheduled_for=s["date"],
        slot=s["slot"],
        confirmed=True,
        db_path=seeded_db,
    )["data"]["booking"]["booking_id"]

    res = simulate_wallet_charge(
        customer_id="C00009",
        booking_id=bid,
        amount_pkr=1000.0,
        confirmed=True,
        db_path=seeded_db,
    )
    assert res["success"] is False
    assert res["status"] == "unauthorized"
