"""Tool for checking provider time-slot availability from SQLite."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from database.db import get_connection
from database.models import ToolResult
from tools.provider_search import resolve_service_name
from utils.security import normalize_area, sanitize_text, validate_date, validate_slot


def check_availability(
    provider_id: str | None = None,
    service_query: str | None = None,
    category: str | None = None,
    area: str | None = None,
    date: str | None = None,
    slot: str | None = None,
    limit: int = 20,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Check unbooked availability slots in provider_availability for Dec 6-12, 2026."""
    if date and not validate_date(date):
        return ToolResult(
            success=False,
            status="invalid_date",
            message="Invalid date format. Please use YYYY-MM-DD (e.g., 2026-12-06).",
            data={"slots": []},
            error="invalid_date",
        ).model_dump()

    if slot and not validate_slot(slot):
        return ToolResult(
            success=False,
            status="invalid_slot",
            message="Invalid time slot format. Valid slots look like 09:00, 11:00, 13:00, 15:00, 17:00, 19:00.",
            data={"slots": []},
            error="invalid_slot",
        ).model_dump()

    canonical_area = normalize_area(area) if area else None
    resolved_service = resolve_service_name(service_query)

    with get_connection(db_path) as conn:
        sql = """
            SELECT
                pa.availability_id,
                pa.provider_id,
                p.provider_name,
                p.service_id,
                s.service_name,
                p.category,
                p.areas_served,
                p.rating_avg,
                p.verified,
                s.min_price_pkr,
                s.max_price_pkr,
                pa.date,
                pa.slot
            FROM provider_availability pa
            JOIN providers p ON pa.provider_id = p.provider_id
            JOIN services s ON p.service_id = s.service_id
            WHERE pa.is_booked = 0
        """
        params: list[Any] = []

        if provider_id:
            sql += " AND UPPER(pa.provider_id) = UPPER(?)"
            params.append(sanitize_text(provider_id, 20))
        if category:
            sql += " AND LOWER(p.category) = LOWER(?)"
            params.append(sanitize_text(category, 60))
        if resolved_service:
            sql += " AND LOWER(s.service_name) LIKE LOWER(?)"
            params.append(f"%{resolved_service}%")
        if date:
            sql += " AND pa.date = ?"
            params.append(date.strip())
        if slot:
            sql += " AND pa.slot = ?"
            params.append(slot.strip())

        sql += " ORDER BY pa.date ASC, pa.slot ASC, p.verified DESC, p.rating_avg DESC"
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]

    if canonical_area:
        rows = [
            r
            for r in rows
            if canonical_area in [a.strip() for a in str(r["areas_served"]).split(";")]
        ]

    for r in rows:
        r["verified"] = bool(r["verified"])

    rows = rows[:limit]
    if not rows:
        return ToolResult(
            success=False,
            status="no_slots",
            message="No available slots found for the requested provider, date, or area.",
            data={"slots": []},
            error="no_available_slots",
        ).model_dump()

    return ToolResult(
        success=True,
        status="ok",
        message=f"Found {len(rows)} available slot(s).",
        data={"slots": rows},
    ).model_dump()
