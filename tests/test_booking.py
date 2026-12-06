"""Automated tests for provider search, availability, and booking lifecycle tools."""

from __future__ import annotations

from pathlib import Path

from tools.availability import check_availability
from tools.booking import (
    cancel_booking,
    create_booking,
    get_booking_history,
    reschedule_booking,
)
from tools.provider_search import get_service_details, search_providers


def test_search_providers_and_service_details(seeded_db: Path) -> None:
    svc = get_service_details(service_query="Plumber", db_path=seeded_db)
    assert svc["success"] is True
    assert svc["data"]["services"][0]["service_id"] == "S003"

    prov = search_providers(service_query="Electrician", area="Gulshan-e-Iqbal", db_path=seeded_db)
    assert prov["success"] is True
    assert len(prov["data"]["providers"]) >= 1
    for p in prov["data"]["providers"]:
        assert "Gulshan-e-Iqbal" in p["areas_served"]


def test_booking_confirmation_and_duplicate_guard(seeded_db: Path) -> None:
    slots = check_availability(service_query="Plumber", area="DHA", limit=1, db_path=seeded_db)
    assert slots["success"] is True
    s = slots["data"]["slots"][0]

    # Without confirmation -> blocked
    unconfirmed = create_booking(
        customer_id="C00001",
        provider_id=s["provider_id"],
        service_id=s["service_id"],
        area="DHA",
        scheduled_for=s["date"],
        slot=s["slot"],
        confirmed=False,
        db_path=seeded_db,
    )
    assert unconfirmed["success"] is False
    assert unconfirmed["status"] == "confirmation_required"

    # With confirmation -> persisted
    created = create_booking(
        customer_id="C00001",
        provider_id=s["provider_id"],
        service_id=s["service_id"],
        area="DHA",
        scheduled_for=s["date"],
        slot=s["slot"],
        confirmed=True,
        db_path=seeded_db,
    )
    assert created["success"] is True
    bid = created["data"]["booking"]["booking_id"]

    # Duplicate booking -> blocked
    dup = create_booking(
        customer_id="C00001",
        provider_id=s["provider_id"],
        service_id=s["service_id"],
        area="DHA",
        scheduled_for=s["date"],
        slot=s["slot"],
        confirmed=True,
        db_path=seeded_db,
    )
    assert dup["success"] is False
    assert dup["status"] == "duplicate_booking"

    # Another customer cannot view private booking
    unauth = get_booking_history(customer_id="C00002", booking_id=bid, db_path=seeded_db)
    assert unauth["success"] is False
    assert unauth["status"] == "unauthorized"


def test_reschedule_and_cancel_booking(seeded_db: Path) -> None:
    avail = check_availability(service_query="Electrician", area="Clifton", limit=5, db_path=seeded_db)
    slots = avail["data"]["slots"]
    # Pick a provider with at least 2 slots
    by_prov: dict[str, list[dict]] = {}
    for sl in slots:
        by_prov.setdefault(sl["provider_id"], []).append(sl)
    prov_slots = next(v for v in by_prov.values() if len(v) >= 2)
    s1, s2 = prov_slots[0], prov_slots[1]

    created = create_booking(
        customer_id="C00003",
        provider_id=s1["provider_id"],
        service_id=s1["service_id"],
        area="Clifton",
        scheduled_for=s1["date"],
        slot=s1["slot"],
        confirmed=True,
        db_path=seeded_db,
    )
    bid = created["data"]["booking"]["booking_id"]

    resch = reschedule_booking(
        booking_id=bid,
        customer_id="C00003",
        new_date=s2["date"],
        new_slot=s2["slot"],
        confirmed=True,
        db_path=seeded_db,
    )
    assert resch["success"] is True
    assert resch["data"]["new_slot"] == s2["slot"]

    # Late home service cancellation -> PKR 200 fee
    cancelled = cancel_booking(
        booking_id=bid,
        customer_id="C00003",
        reason="Plan changed",
        confirmed=True,
        hours_before_slot=1.0,
        db_path=seeded_db,
    )
    assert cancelled["success"] is True
    assert cancelled["data"]["late_fee_pkr"] == 200.0
