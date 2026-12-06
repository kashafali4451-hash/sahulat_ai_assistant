"""Health Appointments Specialist Agent with strict non-diagnosis medical guardrails."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from agents.nlu_helpers import wants_to_book
from tools.availability import check_availability
from tools.booking import cancel_booking, create_booking, reschedule_booking
from tools.provider_search import get_service_details, resolve_service_name, search_providers

_HEALTH_HINTS = (
    "gp consultation",
    "doctor",
    "gp",
    "physician",
    "consultation",
    "lab test",
    "blood test",
    "lab",
    "physiotherapy",
    "physio",
    "dental",
    "dentist",
    "daant",
)


class HealthAppointmentsAgent:
    """Specialist agent for scheduling non-emergency healthcare appointments in Karachi."""

    name = "HealthAppointmentsAgent"

    @staticmethod
    def extract_health_service(text: str) -> str | None:
        lower = text.lower()
        for hint in sorted(_HEALTH_HINTS, key=len, reverse=True):
            if hint in lower:
                return resolve_service_name(hint)
        return None

    def handle(
        self,
        user_message: str,
        customer_id: str,
        session: dict[str, Any],
        entities: dict[str, Any],
        intent: str,
        slot_context: dict[str, Any] | None = None,
        db_path: str | Path | None = None,
    ) -> dict[str, Any]:
        """Handle health appointment discovery, slot checks, booking preview, or changes."""
        tools_used: list[dict[str, Any]] = []
        ctx = slot_context or {}
        area = entities.get("area") or ctx.get("area") or session.get("selected_area")
        service_name = self.extract_health_service(user_message) or ctx.get("service_name") or "GP Consultation"
        is_booking_flow = wants_to_book(user_message) or bool(ctx.get("wants_to_book"))

        if intent == "cancel_booking":
            booking_id = entities.get("booking_id")
            if not booking_id:
                return {
                    "reply": "Please provide your health appointment Booking ID (e.g., B000620) to cancel.",
                    "tools_used": tools_used,
                    "requires_confirmation": False,
                    "pending_action": None,
                }
            res = cancel_booking(
                booking_id=booking_id,
                customer_id=customer_id,
                confirmed=False,
                db_path=db_path,
            )
            tools_used.append({"tool": "cancel_booking", "status": res["status"]})
            if res["status"] == "confirmation_required":
                data = res["data"]
                return {
                    "reply": (
                        f"Please confirm cancelling your health appointment **{data['booking_id']}** "
                        f"({data['service_name']} on {data['scheduled_for']}). "
                        f"Health cancellations have **PKR {data['late_fee_pkr']:,.0f}** fee.\n\n"
                        "Reply **Yes / Confirm** to proceed."
                    ),
                    "tools_used": tools_used,
                    "requires_confirmation": True,
                    "pending_action": {
                        "type": "cancel_booking",
                        "agent": self.name,
                        "booking_id": data["booking_id"],
                    },
                }
            return {
                "reply": res["message"],
                "tools_used": tools_used,
                "requires_confirmation": False,
                "pending_action": None,
            }

        if intent == "reschedule_booking":
            booking_id = entities.get("booking_id")
            new_date = entities.get("date")
            new_slot = entities.get("slot")
            if not booking_id or not new_date or not new_slot:
                return {
                    "reply": (
                        "To reschedule your health appointment, please provide the **Booking ID**, "
                        "**new date** (YYYY-MM-DD), and **new time slot** (HH:MM)."
                    ),
                    "tools_used": tools_used,
                    "requires_confirmation": False,
                    "pending_action": None,
                }
            res = reschedule_booking(
                booking_id=booking_id,
                customer_id=customer_id,
                new_date=new_date,
                new_slot=new_slot,
                confirmed=False,
                db_path=db_path,
            )
            tools_used.append({"tool": "reschedule_booking", "status": res["status"]})
            if res["status"] == "confirmation_required":
                return {
                    "reply": (
                        f"Please confirm rescheduling appointment **{booking_id}** to **{new_date} at {new_slot}**.\n\n"
                        "Reply **Yes / Confirm** to proceed."
                    ),
                    "tools_used": tools_used,
                    "requires_confirmation": True,
                    "pending_action": {
                        "type": "reschedule_booking",
                        "agent": self.name,
                        "booking_id": booking_id,
                        "new_date": new_date,
                        "new_slot": new_slot,
                    },
                }
            return {
                "reply": res["message"],
                "tools_used": tools_used,
                "requires_confirmation": False,
                "pending_action": None,
            }

        svc_res = get_service_details(category="Health", db_path=db_path)
        tools_used.append({"tool": "get_service_details", "status": svc_res["status"]})

        prov_res = search_providers(
            service_query=service_name,
            category="Health",
            area=area,
            limit=5,
            db_path=db_path,
        )
        tools_used.append({"tool": "search_providers", "status": prov_res["status"]})

        if not prov_res["success"]:
            return {
                "reply": prov_res["message"],
                "tools_used": tools_used,
                "requires_confirmation": False,
                "pending_action": None,
            }

        providers = prov_res["data"]["providers"]
        chosen = providers[0]
        if entities.get("provider_id"):
            for p in providers:
                if p["provider_id"] == entities["provider_id"]:
                    chosen = p
                    break

        chosen_date = entities.get("date") or ctx.get("date")
        chosen_time = entities.get("slot") or ctx.get("slot")

        if not entities.get("provider_id") and chosen_date and chosen_time:
            slot_search = check_availability(
                service_query=chosen["service_name"],
                category="Health",
                area=area,
                date=chosen_date,
                slot=chosen_time,
                limit=5,
                db_path=db_path,
            )
            tools_used.append({"tool": "check_availability", "status": slot_search["status"]})
            slots = slot_search["data"].get("slots", [])
            if slots:
                matched_pid = slots[0]["provider_id"]
                for p in providers:
                    if p["provider_id"] == matched_pid:
                        chosen = p
                        break
        else:
            avail_res = check_availability(
                provider_id=chosen["provider_id"],
                date=chosen_date,
                slot=chosen_time,
                limit=5,
                db_path=db_path,
            )
            tools_used.append({"tool": "check_availability", "status": avail_res["status"]})
            slots = avail_res["data"].get("slots", [])

        if is_booking_flow and chosen_date and chosen_time and area:
            if not slots:
                return {
                    "reply": (
                        f"Health provider **{chosen['provider_name']}** (`{chosen['provider_id']}`) has no open "
                        f"slot on **{entities['date']} at {entities['slot']}**. Please pick another date/slot."
                    ),
                    "tools_used": tools_used,
                    "requires_confirmation": False,
                    "pending_action": None,
                }
            chosen_slot = slots[0]
            quoted_price = round((chosen["min_price_pkr"] + chosen["max_price_pkr"]) / 2.0, 0)
            preview_res = create_booking(
                customer_id=customer_id,
                provider_id=chosen["provider_id"],
                service_id=chosen["service_id"],
                area=area,
                scheduled_for=chosen_slot["date"],
                slot=chosen_slot["slot"],
                quoted_price_pkr=quoted_price,
                confirmed=False,
                db_path=db_path,
            )
            tools_used.append({"tool": "create_booking", "status": preview_res["status"]})
            return {
                "reply": (
                    f"**Health Appointment Confirmation Required**\n"
                    f"- **Service:** {chosen['service_name']} (`{chosen['service_id']}`)\n"
                    f"- **Provider:** {chosen['provider_name']} (`{chosen['provider_id']}`, "
                    f"{'Verified' if chosen['verified'] else 'Standard'}, Rating {chosen['rating_avg']}/5)\n"
                    f"- **Karachi Area:** {area}\n"
                    f"- **Date & Slot:** {chosen_slot['date']} at {chosen_slot['slot']}\n"
                    f"- **Official Fee Range:** PKR {chosen['min_price_pkr']:,.0f} - {chosen['max_price_pkr']:,.0f} "
                    f"(Estimated: **PKR {quoted_price:,.0f}**)\n\n"
                    "*Note: Sahulat AI does not provide medical diagnoses or emergency care.*\n\n"
                    "Reply **Yes / Confirm** to book this appointment, or **No** to cancel."
                ),
                "tools_used": tools_used,
                "requires_confirmation": True,
                "pending_action": {
                    "type": "create_booking",
                    "agent": self.name,
                    "provider_id": chosen["provider_id"],
                    "provider_name": chosen["provider_name"],
                    "service_id": chosen["service_id"],
                    "service_name": chosen["service_name"],
                    "area": area,
                    "scheduled_for": chosen_slot["date"],
                    "slot": chosen_slot["slot"],
                    "quoted_price_pkr": quoted_price,
                },
            }

        provider_lines = [
            f"- **{p['provider_name']}** (`{p['provider_id']}`) | "
            f"{'Verified' if p['verified'] else 'Standard'} | Rating {p['rating_avg']}/5 | "
            f"PKR {p['min_price_pkr']:,.0f}-{p['max_price_pkr']:,.0f}"
            for p in providers[:3]
        ]
        slot_str = (
            ", ".join(f"{s['date']} {s['slot']}" for s in slots[:4])
            if slots
            else "No open slots found for this filter"
        )
        area_label = area or "Karachi"
        follow_context = None
        if is_booking_flow and (not chosen_date or not chosen_time or not area):
            follow_context = {
                "mode": "slot_filling",
                "agent": self.name,
                "service_name": chosen["service_name"],
                "area": area,
                "date": chosen_date,
                "slot": chosen_time,
                "wants_to_book": True,
            }
        return {
            "reply": (
                f"Here are available **{chosen['service_name']}** providers in **{area_label}**:\n"
                + "\n".join(provider_lines)
                + f"\n\n**Available slots for {chosen['provider_name']} (`{chosen['provider_id']}`):** {slot_str}\n\n"
                "To book, please share your **Karachi area**, **preferred date** (e.g., 2026-12-06), "
                "**time slot** (e.g., 11:00), and brief visit reason. *(Reminder: Sahulat AI cannot provide medical diagnoses.)*"
            ),
            "tools_used": tools_used,
            "requires_confirmation": False,
            "pending_action": follow_context,
        }
