"""Booking lifecycle tools: create, cancel, reschedule, and inspect booking history."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from database.db import get_connection
from database.models import ToolResult
from utils.security import (
    normalize_area,
    sanitize_text,
    validate_customer_id,
    validate_date,
    validate_slot,
)


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _next_booking_id(conn: Any) -> str:
    row = conn.execute(
        "SELECT booking_id FROM bookings ORDER BY booking_id DESC LIMIT 1"
    ).fetchone()
    if not row:
        return "B000001"
    last_num = int(str(row["booking_id"]).lstrip("B"))
    return f"B{last_num + 1:06d}"


def create_booking(
    customer_id: str,
    provider_id: str,
    service_id: str,
    area: str,
    scheduled_for: str,
    slot: str,
    quoted_price_pkr: float | None = None,
    confirmed: bool = False,
    session_id: str | None = None,
    channel: str = "AI Assistant",
    notes: str = "",
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Create a persistent booking in SQLite after strict validation and explicit user confirmation."""
    if not validate_customer_id(customer_id):
        return ToolResult(
            success=False,
            status="invalid_customer",
            message="Valid synthetic customer ID (e.g., C00001) is required.",
            error="invalid_customer_id",
        ).model_dump()

    canonical_area = normalize_area(area)
    if not canonical_area:
        return ToolResult(
            success=False,
            status="invalid_area",
            message="Please select a valid Karachi service area.",
            error="invalid_area",
        ).model_dump()

    if not validate_date(scheduled_for) or not validate_slot(slot):
        return ToolResult(
            success=False,
            status="invalid_datetime",
            message="Valid scheduled date (YYYY-MM-DD) and time slot (HH:MM) are required.",
            error="invalid_datetime",
        ).model_dump()

    if not confirmed:
        return ToolResult(
            success=False,
            status="confirmation_required",
            message=(
                "Explicit user confirmation is required before creating a booking. "
                "Please confirm the provider, service, date, time slot, and quoted price range."
            ),
            data={
                "requires_confirmation": True,
                "preview": {
                    "customer_id": customer_id,
                    "provider_id": provider_id,
                    "service_id": service_id,
                    "area": canonical_area,
                    "scheduled_for": scheduled_for,
                    "slot": slot,
                    "quoted_price_pkr": quoted_price_pkr,
                },
            },
            error="confirmation_required",
        ).model_dump()

    with get_connection(db_path) as conn:
        cust = conn.execute(
            "SELECT customer_id FROM customers WHERE customer_id = ?", (customer_id,)
        ).fetchone()
        if not cust:
            return ToolResult(
                success=False,
                status="not_found",
                message=f"Customer '{customer_id}' does not exist.",
                error="customer_not_found",
            ).model_dump()

        prov = conn.execute(
            """
            SELECT p.*, s.service_name, s.min_price_pkr, s.max_price_pkr
            FROM providers p
            JOIN services s ON p.service_id = s.service_id
            WHERE UPPER(p.provider_id) = UPPER(?)
            """,
            (sanitize_text(provider_id, 20),),
        ).fetchone()
        if not prov:
            return ToolResult(
                success=False,
                status="not_found",
                message=f"Provider '{provider_id}' was not found.",
                error="provider_not_found",
            ).model_dump()

        if prov["service_id"].upper() != sanitize_text(service_id, 20).upper():
            return ToolResult(
                success=False,
                status="service_mismatch",
                message=(
                    f"Provider {prov['provider_name']} offers {prov['service_name']} "
                    f"({prov['service_id']}), not {service_id}."
                ),
                error="service_mismatch",
            ).model_dump()

        served_areas = [a.strip() for a in str(prov["areas_served"]).split(";")]
        if canonical_area not in served_areas:
            return ToolResult(
                success=False,
                status="area_not_served",
                message=(
                    f"Provider {prov['provider_name']} does not serve {canonical_area}. "
                    f"Areas served: {', '.join(served_areas)}."
                ),
                error="area_not_served",
            ).model_dump()

        # Check duplicate active booking for same customer
        dup = conn.execute(
            """
            SELECT booking_id FROM bookings
            WHERE customer_id = ?
              AND (provider_id = ? OR service_id = ?)
              AND scheduled_for = ?
              AND slot = ?
              AND status IN ('Pending', 'Confirmed', 'In Progress')
            """,
            (customer_id, prov["provider_id"], prov["service_id"], scheduled_for, slot),
        ).fetchone()
        if dup:
            return ToolResult(
                success=False,
                status="duplicate_booking",
                message=(
                    f"Duplicate booking blocked: you already have an active booking "
                    f"({dup['booking_id']}) for {scheduled_for} at {slot}."
                ),
                data={"existing_booking_id": dup["booking_id"]},
                error="duplicate_booking",
            ).model_dump()

        # Verify slot availability
        avail = conn.execute(
            """
            SELECT availability_id, is_booked FROM provider_availability
            WHERE provider_id = ? AND date = ? AND slot = ?
            """,
            (prov["provider_id"], scheduled_for, slot),
        ).fetchone()
        if not avail:
            return ToolResult(
                success=False,
                status="slot_unavailable",
                message=f"No availability slot exists for {prov['provider_name']} on {scheduled_for} at {slot}.",
                error="slot_not_found",
            ).model_dump()
        if avail["is_booked"] == 1:
            return ToolResult(
                success=False,
                status="slot_already_booked",
                message=f"The slot on {scheduled_for} at {slot} is already booked.",
                error="slot_already_booked",
            ).model_dump()

        min_p = float(prov["min_price_pkr"])
        max_p = float(prov["max_price_pkr"])
        if quoted_price_pkr is None:
            price = round((min_p + max_p) / 2.0, 2)
        else:
            price = float(quoted_price_pkr)
            if price < min_p or price > max_p:
                return ToolResult(
                    success=False,
                    status="invalid_price",
                    message=(
                        f"Quoted price PKR {price:,.0f} must be within the official range "
                        f"PKR {min_p:,.0f} - PKR {max_p:,.0f}."
                    ),
                    error="price_out_of_range",
                ).model_dump()

        booking_id = _next_booking_id(conn)
        now = _now_iso()
        conn.execute(
            """
            INSERT INTO bookings (
                booking_id, customer_id, provider_id, service_id, area,
                booked_at, scheduled_for, slot, status, quoted_price_pkr,
                channel, notes, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Pending', ?, ?, ?, ?)
            """,
            (
                booking_id,
                customer_id,
                prov["provider_id"],
                prov["service_id"],
                canonical_area,
                now,
                scheduled_for,
                slot,
                price,
                channel,
                sanitize_text(notes, 300),
                now,
            ),
        )
        conn.execute(
            "UPDATE provider_availability SET is_booked = 1 WHERE availability_id = ?",
            (avail["availability_id"],),
        )
        conn.execute(
            """
            INSERT INTO booking_history (
                booking_id, customer_id, action, old_status, new_status, details, performed_by, created_at
            ) VALUES (?, ?, 'CREATED', NULL, 'Pending', ?, ?, ?)
            """,
            (
                booking_id,
                customer_id,
                f"Booked {prov['service_name']} with {prov['provider_name']} on {scheduled_for} at {slot} in {canonical_area} (PKR {price:,.0f})",
                channel,
                now,
            ),
        )

    return ToolResult(
        success=True,
        status="created",
        message=(
            f"Booking {booking_id} confirmed! {prov['service_name']} with {prov['provider_name']} "
            f"in {canonical_area} on {scheduled_for} at {slot} (Quoted: PKR {price:,.0f})."
        ),
        data={
            "booking": {
                "booking_id": booking_id,
                "customer_id": customer_id,
                "provider_id": prov["provider_id"],
                "provider_name": prov["provider_name"],
                "service_id": prov["service_id"],
                "service_name": prov["service_name"],
                "category": prov["category"],
                "area": canonical_area,
                "scheduled_for": scheduled_for,
                "slot": slot,
                "status": "Pending",
                "quoted_price_pkr": price,
                "min_price_pkr": min_p,
                "max_price_pkr": max_p,
                "booked_at": now,
            }
        },
    ).model_dump()


def cancel_booking(
    booking_id: str,
    customer_id: str,
    reason: str = "",
    confirmed: bool = False,
    hours_before_slot: float | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Cancel a customer's own booking after ownership check and explicit confirmation."""
    bid = sanitize_text(booking_id, 20).upper()
    if not bid or not validate_customer_id(customer_id):
        return ToolResult(
            success=False,
            status="invalid_input",
            message="Valid booking ID and customer ID are required.",
            error="invalid_input",
        ).model_dump()

    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT b.*, s.category, s.service_name, p.provider_name
            FROM bookings b
            JOIN services s ON b.service_id = s.service_id
            JOIN providers p ON b.provider_id = p.provider_id
            WHERE UPPER(b.booking_id) = ?
            """,
            (bid,),
        ).fetchone()

        if not row:
            return ToolResult(
                success=False,
                status="not_found",
                message=f"Booking {bid} was not found.",
                error="booking_not_found",
            ).model_dump()

        if row["customer_id"] != customer_id:
            return ToolResult(
                success=False,
                status="unauthorized",
                message="Access denied: you can only view or cancel your own bookings.",
                error="unauthorized_booking_access",
            ).model_dump()

        if row["status"] in ("Cancelled", "Completed"):
            return ToolResult(
                success=False,
                status="invalid_status",
                message=f"Booking {bid} is already '{row['status']}' and cannot be cancelled.",
                error="cannot_cancel_status",
            ).model_dump()

        # Cancellation fee rule grounded in sahulat_policies_faq.md:
        # Free cancellation up to 2 hours before the slot.
        # Late cancellation fee: PKR 200 for Home Services, none for Health or Education.
        late_fee_pkr = 0.0
        if hours_before_slot is not None and hours_before_slot < 2.0:
            if row["category"] == "Home Services":
                late_fee_pkr = 200.0

        if not confirmed:
            return ToolResult(
                success=False,
                status="confirmation_required",
                message=(
                    f"Please confirm cancellation of booking {bid} ({row['service_name']} on "
                    f"{row['scheduled_for']}). Cancellation fee: PKR {late_fee_pkr:,.0f}."
                ),
                data={
                    "requires_confirmation": True,
                    "booking_id": bid,
                    "service_name": row["service_name"],
                    "scheduled_for": row["scheduled_for"],
                    "late_fee_pkr": late_fee_pkr,
                },
                error="confirmation_required",
            ).model_dump()

        now = _now_iso()
        old_status = row["status"]
        conn.execute(
            "UPDATE bookings SET status = 'Cancelled', updated_at = ? WHERE booking_id = ?",
            (now, bid),
        )
        if row["slot"]:
            conn.execute(
                """
                UPDATE provider_availability
                SET is_booked = 0
                WHERE provider_id = ? AND date = ? AND slot = ?
                """,
                (row["provider_id"], row["scheduled_for"], row["slot"]),
            )
        conn.execute(
            """
            INSERT INTO booking_history (
                booking_id, customer_id, action, old_status, new_status, details, performed_by, created_at
            ) VALUES (?, ?, 'CANCELLED', ?, 'Cancelled', ?, 'AI Assistant', ?)
            """,
            (
                bid,
                customer_id,
                old_status,
                f"Cancelled. Fee: PKR {late_fee_pkr:,.0f}. Reason: {sanitize_text(reason, 200) or 'Customer request'}",
                now,
            ),
        )

    return ToolResult(
        success=True,
        status="cancelled",
        message=(
            f"Booking {bid} ({row['service_name']}) has been cancelled. "
            f"Applicable late cancellation fee: PKR {late_fee_pkr:,.0f}."
        ),
        data={
            "booking_id": bid,
            "old_status": old_status,
            "new_status": "Cancelled",
            "late_fee_pkr": late_fee_pkr,
        },
    ).model_dump()


def reschedule_booking(
    booking_id: str,
    customer_id: str,
    new_date: str,
    new_slot: str,
    confirmed: bool = False,
    hours_before_slot: float | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Reschedule an active customer booking to an available slot after explicit confirmation."""
    bid = sanitize_text(booking_id, 20).upper()
    if not bid or not validate_customer_id(customer_id):
        return ToolResult(
            success=False,
            status="invalid_input",
            message="Valid booking ID and customer ID are required.",
            error="invalid_input",
        ).model_dump()

    if not validate_date(new_date) or not validate_slot(new_slot):
        return ToolResult(
            success=False,
            status="invalid_datetime",
            message="Valid new date (YYYY-MM-DD) and slot (HH:MM) are required.",
            error="invalid_datetime",
        ).model_dump()

    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT b.*, s.category, s.service_name, p.provider_name
            FROM bookings b
            JOIN services s ON b.service_id = s.service_id
            JOIN providers p ON b.provider_id = p.provider_id
            WHERE UPPER(b.booking_id) = ?
            """,
            (bid,),
        ).fetchone()
        if not row:
            return ToolResult(
                success=False,
                status="not_found",
                message=f"Booking {bid} was not found.",
                error="booking_not_found",
            ).model_dump()

        if row["customer_id"] != customer_id:
            return ToolResult(
                success=False,
                status="unauthorized",
                message="Access denied: you can only reschedule your own bookings.",
                error="unauthorized_booking_access",
            ).model_dump()

        if row["status"] in ("Cancelled", "Completed", "No-show"):
            return ToolResult(
                success=False,
                status="invalid_status",
                message=f"Booking {bid} with status '{row['status']}' cannot be rescheduled.",
                error="cannot_reschedule_status",
            ).model_dump()

        if hours_before_slot is not None and hours_before_slot < 2.0:
            return ToolResult(
                success=False,
                status="policy_window_closed",
                message="Free rescheduling is only permitted up to 2 hours before the booked slot.",
                error="reschedule_window_closed",
            ).model_dump()

        avail = conn.execute(
            """
            SELECT availability_id, is_booked FROM provider_availability
            WHERE provider_id = ? AND date = ? AND slot = ?
            """,
            (row["provider_id"], new_date, new_slot),
        ).fetchone()
        if not avail or avail["is_booked"] == 1:
            return ToolResult(
                success=False,
                status="slot_unavailable",
                message=f"Provider {row['provider_name']} is not available on {new_date} at {new_slot}.",
                error="slot_unavailable",
            ).model_dump()

        if not confirmed:
            return ToolResult(
                success=False,
                status="confirmation_required",
                message=(
                    f"Please confirm rescheduling booking {bid} ({row['service_name']}) "
                    f"to {new_date} at {new_slot}."
                ),
                data={
                    "requires_confirmation": True,
                    "booking_id": bid,
                    "new_date": new_date,
                    "new_slot": new_slot,
                },
                error="confirmation_required",
            ).model_dump()

        now = _now_iso()
        if row["slot"]:
            conn.execute(
                """
                UPDATE provider_availability
                SET is_booked = 0
                WHERE provider_id = ? AND date = ? AND slot = ?
                """,
                (row["provider_id"], row["scheduled_for"], row["slot"]),
            )
        conn.execute(
            "UPDATE provider_availability SET is_booked = 1 WHERE availability_id = ?",
            (avail["availability_id"],),
        )
        conn.execute(
            """
            UPDATE bookings
            SET scheduled_for = ?, slot = ?, updated_at = ?
            WHERE booking_id = ?
            """,
            (new_date, new_slot, now, bid),
        )
        conn.execute(
            """
            INSERT INTO booking_history (
                booking_id, customer_id, action, old_status, new_status, details, performed_by, created_at
            ) VALUES (?, ?, 'RESCHEDULED', ?, ?, ?, 'AI Assistant', ?)
            """,
            (
                bid,
                customer_id,
                row["status"],
                row["status"],
                f"Rescheduled from {row['scheduled_for']} {row['slot']} to {new_date} {new_slot}",
                now,
            ),
        )

    return ToolResult(
        success=True,
        status="rescheduled",
        message=f"Booking {bid} rescheduled to {new_date} at {new_slot}.",
        data={
            "booking_id": bid,
            "new_date": new_date,
            "new_slot": new_slot,
            "provider_name": row["provider_name"],
            "service_name": row["service_name"],
        },
    ).model_dump()


def get_booking_history(
    customer_id: str,
    booking_id: str | None = None,
    status: str | None = None,
    limit: int = 20,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Fetch bookings and audit history strictly belonging to customer_id."""
    if not validate_customer_id(customer_id):
        return ToolResult(
            success=False,
            status="invalid_customer",
            message="Valid customer ID is required.",
            data={"bookings": []},
            error="invalid_customer_id",
        ).model_dump()

    with get_connection(db_path) as conn:
        if booking_id:
            bid = sanitize_text(booking_id, 20).upper()
            owner_check = conn.execute(
                "SELECT customer_id FROM bookings WHERE UPPER(booking_id) = ?", (bid,)
            ).fetchone()
            if owner_check and owner_check["customer_id"] != customer_id:
                return ToolResult(
                    success=False,
                    status="unauthorized",
                    message="Access denied: you cannot view another customer's private booking.",
                    data={"bookings": []},
                    error="unauthorized_booking_access",
                ).model_dump()

        sql = """
            SELECT
                b.booking_id,
                b.customer_id,
                b.provider_id,
                p.provider_name,
                b.service_id,
                s.service_name,
                s.category,
                b.area,
                b.booked_at,
                b.scheduled_for,
                b.slot,
                b.status,
                b.quoted_price_pkr,
                b.channel,
                b.notes,
                (
                    SELECT COALESCE(SUM(pt.amount_pkr), 0)
                    FROM payment_transactions pt
                    WHERE pt.booking_id = b.booking_id AND pt.status = 'Completed'
                ) AS paid_amount_pkr
            FROM bookings b
            JOIN providers p ON b.provider_id = p.provider_id
            JOIN services s ON b.service_id = s.service_id
            WHERE b.customer_id = ?
        """
        params: list[Any] = [customer_id]

        if booking_id:
            sql += " AND UPPER(b.booking_id) = ?"
            params.append(sanitize_text(booking_id, 20).upper())
        if status:
            sql += " AND LOWER(b.status) = LOWER(?)"
            params.append(sanitize_text(status, 30))

        sql += " ORDER BY b.booked_at DESC, b.booking_id DESC LIMIT ?"
        params.append(limit)
        bookings = [dict(r) for r in conn.execute(sql, params).fetchall()]

        history_rows = conn.execute(
            """
            SELECT history_id, booking_id, action, old_status, new_status, details, performed_by, created_at
            FROM booking_history
            WHERE customer_id = ?
            ORDER BY history_id DESC
            LIMIT 30
            """,
            (customer_id,),
        ).fetchall()
        history = [dict(h) for h in history_rows]

    return ToolResult(
        success=True,
        status="ok",
        message=f"Found {len(bookings)} booking(s) for customer {customer_id}.",
        data={"bookings": bookings, "audit_history": history},
    ).model_dump()
