"""Policy & Support Specialist Agent grounded strictly in sahulat_policies_faq.md."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from tools.booking import get_booking_history
from tools.policy_retrieval import create_support_ticket, retrieve_policy

_SAFETY_COMPLAINT_RE = re.compile(
    r"\b(unsafe|harass|harassment|threat|misbehave|abuse|danger|safety\s+issue|complaint\s+urgent)\b",
    re.IGNORECASE,
)
_PAYMENT_ISSUE_RE = re.compile(
    r"\b(deduct|deducted|kat\s*gaye|overcharg|charged\s+more|failed\s+payment|confirm\s+nahi|not\s+confirmed)\b",
    re.IGNORECASE,
)


class PolicySupportAgent:
    """Specialist agent answering policies from sahulat_policies_faq.md and handling support tickets."""

    name = "PolicySupportAgent"

    def handle(
        self,
        user_message: str,
        customer_id: str,
        session: dict[str, Any],
        entities: dict[str, Any],
        intent: str,
        db_path: str | Path | None = None,
    ) -> dict[str, Any]:
        """Answer policy questions strictly from FAQ or create/escalate support tickets."""
        tools_used: list[dict[str, Any]] = []
        policy_res = retrieve_policy(user_message)
        tools_used.append({"tool": "retrieve_policy", "status": policy_res["status"]})

        sections = policy_res["data"].get("sections", [])
        faq_blocks = []
        for sec in sections:
            bullets = "\n".join(f"  - {b}" for b in sec["bullets"])
            faq_blocks.append(f"**{sec['section']}** *(Source: sahulat_policies_faq.md)*\n{bullets}")

        is_safety_complaint = bool(_SAFETY_COMPLAINT_RE.search(user_message))
        is_payment_issue = bool(_PAYMENT_ISSUE_RE.search(user_message))
        booking_id = entities.get("booking_id")

        ticket_note = ""
        if is_safety_complaint:
            tkt = create_support_ticket(
                customer_id=customer_id,
                subject="Urgent Safety Complaint",
                description=user_message,
                category="Safety",
                booking_id=booking_id,
                urgent_safety=True,
                db_path=db_path,
            )
            tools_used.append({"tool": "create_support_ticket", "status": tkt["status"]})
            ticket_note = f"\n\n**Escalation Notice:** {tkt['message']}"
        elif is_payment_issue:
            # Check customer's recent bookings if available
            hist = get_booking_history(
                customer_id=customer_id,
                booking_id=booking_id,
                limit=3,
                db_path=db_path,
            )
            tools_used.append({"tool": "get_booking_history", "status": hist["status"]})
            tkt = create_support_ticket(
                customer_id=customer_id,
                subject="Payment Deduction / Verification Issue",
                description=user_message,
                category="Payments",
                booking_id=booking_id if hist["success"] and hist["data"]["bookings"] else None,
                urgent_safety=False,
                db_path=db_path,
            )
            tools_used.append({"tool": "create_support_ticket", "status": tkt["status"]})
            ticket_note = f"\n\n**Support Ticket Logged:** {tkt['message']}"

        reply = (
            "Based on the official **Sahulat Policies & FAQ**:\n\n"
            + "\n\n".join(faq_blocks)
            + ticket_note
        )
        return {
            "reply": reply,
            "tools_used": tools_used,
            "requires_confirmation": False,
            "pending_action": None,
        }
