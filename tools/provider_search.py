"""Tools for searching providers and retrieving service catalogue details from SQLite."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from database.db import get_connection
from database.models import ToolResult
from utils.security import normalize_area, sanitize_text

_SERVICE_SYNONYMS: dict[str, str] = {
    "ac": "AC Repair",
    "ac repair": "AC Repair",
    "air conditioner": "AC Repair",
    "electrician": "Electrician",
    "bijli": "Electrician",
    "wiring": "Electrician",
    "plumber": "Plumber",
    "plumbing": "Plumber",
    "nal": "Plumber",
    "pipe": "Plumber",
    "leak": "Plumber",
    "deep cleaning": "Deep Cleaning",
    "cleaning": "Deep Cleaning",
    "cleaner": "Deep Cleaning",
    "safai": "Deep Cleaning",
    "carpenter": "Carpenter",
    "woodwork": "Carpenter",
    "furniture": "Carpenter",
    "pest": "Pest Control",
    "pest control": "Pest Control",
    "termite": "Pest Control",
    "doctor": "GP Consultation",
    "gp": "GP Consultation",
    "physician": "GP Consultation",
    "consultation": "GP Consultation",
    "clinic": "GP Consultation",
    "lab": "Lab Test at Home",
    "lab test": "Lab Test at Home",
    "blood test": "Lab Test at Home",
    "physio": "Physiotherapy Session",
    "physiotherapy": "Physiotherapy Session",
    "dentist": "Dental Check-up",
    "dental": "Dental Check-up",
    "tooth": "Dental Check-up",
    "daant": "Dental Check-up",
    "electricity bill": "Electricity Bill",
    "mobile top-up": "Mobile Top-up",
    "internet bill": "Internet Bill",
    "gas bill": "Gas Bill",
    "math tutor": "Home Tutor (Math)",
    "quran": "Quran Tutor",
    "coding": "Coding Class",
}


def resolve_service_name(query: str | None) -> str | None:
    """Resolve English or Roman Urdu query keywords to an official service name."""
    if not query:
        return None
    q = sanitize_text(query, max_length=120).lower()
    if q in _SERVICE_SYNONYMS:
        return _SERVICE_SYNONYMS[q]
    for key, target in sorted(_SERVICE_SYNONYMS.items(), key=lambda kv: len(kv[0]), reverse=True):
        if key in q:
            return target
    return sanitize_text(query, max_length=120)


def get_service_details(
    service_query: str | None = None,
    service_id: str | None = None,
    category: str | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Retrieve official service details and PKR price ranges from the dataset."""
    resolved = resolve_service_name(service_query)
    with get_connection(db_path) as conn:
        sql = "SELECT service_id, category, service_name, min_price_pkr, max_price_pkr FROM services WHERE 1=1"
        params: list[Any] = []

        if service_id:
            sql += " AND UPPER(service_id) = UPPER(?)"
            params.append(sanitize_text(service_id, 20))
        if category:
            sql += " AND LOWER(category) = LOWER(?)"
            params.append(sanitize_text(category, 60))
        if resolved and not service_id:
            sql += " AND (LOWER(service_name) LIKE LOWER(?) OR LOWER(category) LIKE LOWER(?))"
            like = f"%{resolved}%"
            params.extend([like, like])

        sql += " ORDER BY service_id ASC"
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]

    if not rows:
        return ToolResult(
            success=False,
            status="not_found",
            message="No matching services found in the Sahulat catalogue.",
            data={"services": []},
            error="no_matching_service",
        ).model_dump()

    return ToolResult(
        success=True,
        status="ok",
        message=f"Found {len(rows)} matching service(s) in the Sahulat catalogue.",
        data={"services": rows},
    ).model_dump()


def search_providers(
    service_query: str | None = None,
    category: str | None = None,
    area: str | None = None,
    verified_only: bool = False,
    min_rating: float | None = None,
    limit: int = 10,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Search verified/unverified providers from SQLite by service, category, and Karachi area."""
    if limit < 1 or limit > 50:
        limit = 10

    canonical_area = normalize_area(area) if area else None
    if area and not canonical_area:
        return ToolResult(
            success=False,
            status="invalid_area",
            message=(
                f"Area '{sanitize_text(area, 50)}' is not in our Karachi service areas. "
                "Supported areas: Clifton, DHA, FB Area, Gulistan-e-Johar, Gulshan-e-Iqbal, "
                "Korangi, Lyari, Malir, Nazimabad, North Nazimabad, PECHS, Saddar."
            ),
            data={"providers": []},
            error="invalid_area",
        ).model_dump()

    resolved_service = resolve_service_name(service_query)

    with get_connection(db_path) as conn:
        sql = """
            SELECT
                p.provider_id,
                p.provider_name,
                p.service_id,
                s.service_name,
                p.category,
                p.areas_served,
                p.rating_avg,
                p.years_experience,
                p.verified,
                p.joined_date,
                s.min_price_pkr,
                s.max_price_pkr
            FROM providers p
            JOIN services s ON p.service_id = s.service_id
            WHERE 1=1
        """
        params: list[Any] = []

        if category:
            sql += " AND LOWER(p.category) = LOWER(?)"
            params.append(sanitize_text(category, 60))
        if resolved_service:
            sql += " AND (LOWER(s.service_name) LIKE LOWER(?) OR UPPER(p.service_id) = UPPER(?))"
            params.extend([f"%{resolved_service}%", sanitize_text(service_query or "", 20)])
        if verified_only:
            sql += " AND p.verified = 1"
        if min_rating is not None:
            sql += " AND p.rating_avg >= ?"
            params.append(float(min_rating))

        sql += " ORDER BY p.verified DESC, p.rating_avg DESC, p.years_experience DESC"
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]

    if canonical_area:
        filtered = []
        for r in rows:
            served = [a.strip() for a in str(r["areas_served"]).split(";")]
            if canonical_area in served:
                r["verified"] = bool(r["verified"])
                filtered.append(r)
        rows = filtered
    else:
        for r in rows:
            r["verified"] = bool(r["verified"])

    rows = rows[:limit]
    if not rows:
        return ToolResult(
            success=False,
            status="not_found",
            message="No matching providers found for the requested service and area.",
            data={"providers": [], "area": canonical_area, "service": resolved_service},
            error="no_matching_providers",
        ).model_dump()

    return ToolResult(
        success=True,
        status="ok",
        message=f"Found {len(rows)} provider(s) matching your criteria.",
        data={"providers": rows, "area": canonical_area, "service": resolved_service},
    ).model_dump()
