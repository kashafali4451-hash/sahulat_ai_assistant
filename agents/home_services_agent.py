"""Home Services Specialist Agent: search, availability, booking, cancellation, rescheduling."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from agents.nlu_helpers import wants_to_book
from tools.availability import check_availability
from tools.booking import cancel_booking, create_booking, reschedule_booking
from tools.provider_search import get_service_details, resolve_service_name, search_providers

_HOME_SERVICE_HINTS = (
    "plumber",
    "plumbing",
    "nal",
    "pipe",
    "electrician",
    "bijli",
    "ac",
    "air conditioner",
    "cleaning",
    "cleaner",
    "deep cleaning",
    "safai",
    "carpenter",
    "wood",
    "pest",
    "pest control",
)


class HomeServicesAgent:
    """Specialist agent handling Karachi home service discovery and bookings."""

    name = "HomeServicesAgent"

    @staticmethod
    def extract_home_service(text: str) -> str | None:
        lower = text.lower()
        for hint in sorted(_HOME_SERVICE_HINTS, key=len, reverse=True):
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
        """Process home service search, booking preparation, cancellation, or rescheduling."""
        tools_used: list[dict[str, Any]] = []
        ctx = slot_context or {}
        area = entities.get("area") or ctx.get("area") or session.get("selected_area")
        explicit_area = entities.get("area") or ctx.get("area")
        service_name = self.extract_home_service(user_message) or ctx.get("service_name")
        is_booking_flow = wants_to_book(user_message) or bool(ctx.get("wants_to_book"))
        lang = entities.get("language", "English")

        if intent == "cancel_booking":
            booking_id = entities.get("booking_id")
            if not booking_id:
                return {
                    "reply": (
                        "To cancel a booking, please share your Booking ID (for example, B008074). "
                        "You can also view your bookings on the My Bookings page."
                        if lang == "English"
                        else "Booking cancel karne ke liye baraye meharbani apna Booking ID batayein (maslan B008074)."
                    ),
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
                        f"Please confirm: cancel booking **{data['booking_id']}** ({data['service_name']} on "
                        f"{data['scheduled_for']})? Applicable late cancellation fee: **PKR {data['late_fee_pkr']:,.0f}**.\n\n"
                        "Reply **Yes / Confirm** to proceed or **No** to keep your booking."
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
                        "To reschedule a booking, please provide your **Booking ID**, **new date** "
                        "(YYYY-MM-DD, e.g. 2026-12-08), and **new time slot** (e.g. 15:00)."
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
                        f"Please confirm rescheduling booking **{booking_id}** to **{new_date} at {new_slot}**.\n\n"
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

        # Search or book home service
        if not service_name and not entities.get("provider_id"):
            svc_res = get_service_details(category="Home Services", db_path=db_path)
            tools_used.append({"tool": "get_service_details", "status": svc_res["status"]})
            catalog_lines = [
                f"- **{s['service_name']}** (`{s['service_id']}`): PKR {s['min_price_pkr']:,.0f} - {s['max_price_pkr']:,.0f}"
                for s in svc_res["data"].get("services", [])
            ]
            return {
                "reply": (
                    "Which home service do you need, and in which Karachi area?\n\n"
                    "**Available Home Services:**\n" + "\n".join(catalog_lines)
                ),
                "tools_used": tools_used,
                "requires_confirmation": False,
                "pending_action": None,
            }

        # If user asks to book without specifying area and session has none, ask for area
        if is_booking_flow and not explicit_area and not area:
            return {
                "reply": (
                    f"Sure! Which Karachi area do you need the **{service_name}** in? "
                    "(e.g., Gulshan-e-Iqbal, DHA, Clifton, PECHS, North Nazimabad)"
                ),
                "tools_used": tools_used,
                "requires_confirmation": False,
                "pending_action": {
                    "mode": "slot_filling",
                    "agent": self.name,
                    "service_name": service_name,
                    "wants_to_book": True,
                },
            }

        prov_res = search_providers(
            service_query=service_name,
            category="Home Services",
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
        chosen = None
        if entities.get("provider_id"):
            for p in providers:
                if p["provider_id"] == entities["provider_id"]:
                    chosen = p
                    break
        if chosen is None:
            chosen = providers[0]

        chosen_date = entities.get("date") or ctx.get("date")
        chosen_time = entities.get("slot") or ctx.get("slot")

        # If user didn't pick a specific provider_id but requested a date/slot, find the top-rated provider open at that slot
        if not entities.get("provider_id") and chosen_date and chosen_time:
            slot_search = check_availability(
                service_query=chosen["service_name"],
                category="Home Services",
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

        # If user wants to book AND provided explicit area + date + slot (or provider_id + date + slot), prepare confirmation!
        if is_booking_flow and chosen_date and chosen_time and area:
            if not slots:
                return {
                    "reply": (
                        f"Provider **{chosen['provider_name']}** (`{chosen['provider_id']}`) does not have an open slot "
                        f"on **{entities['date']} at {entities['slot']}**. Please choose another date/slot."
                    ),
                    "tools_used": tools_used,
                    "requires_confirmation": False,
                    "pending_action": None,
                }
            chosen_slot = slots[0]
            quoted_price = round((chosen["min_price_pkr"] + chosen["max_price_pkr"]) / 2.0, 0)
            # Verify via create_booking(confirmed=False) so tool guardrail is exercised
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
                    f"**Booking Confirmation Required**\n"
                    f"- **Service:** {chosen['service_name']} (`{chosen['service_id']}`)\n"
                    f"- **Provider:** {chosen['provider_name']} (`{chosen['provider_id']}`, "
                    f"{'Verified' if chosen['verified'] else 'Standard'}, Rating {chosen['rating_avg']}/5)\n"
                    f"- **Karachi Area:** {area}\n"
                    f"- **Date & Slot:** {chosen_slot['date']} at {chosen_slot['slot']}\n"
                    f"- **Price Range:** PKR {chosen['min_price_pkr']:,.0f} - {chosen['max_price_pkr']:,.0f} "
                    f"(Estimated Quote: **PKR {quoted_price:,.0f}**)\n\n"
                    "Please reply **Yes / Confirm** to create this booking, or **No** to cancel."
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

        # Otherwise show providers, price range, and next open slots; if user wanted to book, ask for missing date/slot/area
        lines = []
        for p in providers[:3]:
            badge = "Verified" if p["verified"] else "Standard"
            lines.append(
                f"- **{p['provider_name']}** (`{p['provider_id']}`) | {badge} | "
                f"Rating: {p['rating_avg']}/5 | Exp: {p['years_experience']} yrs | "
                f"PKR {p['min_price_pkr']:,.0f}-{p['max_price_pkr']:,.0f}"
            )

        slot_text = (
            ", ".join(f"{s['date']} {s['slot']}" for s in slots[:4])
            if slots
            else "No open slots in the requested filter"
        )

        missing_prompt = ""
        follow_context = None
        if is_booking_flow:
            missing_parts = []
            if not explicit_area and not area:
                missing_parts.append("Karachi area")
            if not chosen_date:
                missing_parts.append("preferred date (e.g. 2026-12-06 to 2026-12-12)")
            if not chosen_time:
                missing_parts.append("time slot (e.g. 11:00 or 15:00)")
            if missing_parts:
                missing_prompt = (
                    "\n\nTo proceed with booking (and confirm before saving), please share: **"
                    + ", ".join(missing_parts)
                    + "**."
                )
                follow_context = {
                    "mode": "slot_filling",
                    "agent": self.name,
                    "service_name": chosen["service_name"],
                    "area": area,
                    "date": chosen_date,
                    "slot": chosen_time,
                    "wants_to_book": True,
                }

        area_label = area or "Karachi"
        reply = (
            f"Here are top **{chosen['service_name']}** providers in **{area_label}**:\n"
            + "\n".join(lines)
            + f"\n\n**Next available slots for {chosen['provider_name']} (`{chosen['provider_id']}`):** {slot_text}"
            + missing_prompt
        )
        return {
            "reply": reply,
            "tools_used": tools_used,
            "requires_confirmation": False,
            "pending_action": follow_context,
        }
