"""Orchestrator Agent: intent detection, routing, handoffs, memory, and guardrails."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from agents.health_agent import HealthAppointmentsAgent
from agents.home_services_agent import HomeServicesAgent
from agents.llm_client import get_mode_label, llm_parse_intent, llm_polish_reply
from agents.nlu_helpers import (
    extract_entities,
    is_confirmation_message,
    is_rejection_message,
)
from agents.policy_agent import PolicySupportAgent
from database.db import (
    get_connection,
    get_or_create_session,
    log_agent_trace,
    save_conversation_message,
    update_session_state,
)
from database.models import AgentResponse
from tools.booking import (
    cancel_booking,
    create_booking,
    get_booking_history,
    reschedule_booking,
)
from tools.payments import simulate_wallet_charge
from utils.security import check_safety_and_scope, sanitize_text


class OrchestratorAgent:
    """Main coordinator routing requests between Home, Health, and Policy/Support agents."""

    name = "OrchestratorAgent"

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = db_path
        self.home_agent = HomeServicesAgent()
        self.health_agent = HealthAppointmentsAgent()
        self.policy_agent = PolicySupportAgent()

    def _classify_intent(self, text: str, entities: dict[str, Any]) -> str:
        lower = text.lower()

        # Check deterministic bilingual patterns first for high reliability
        if re.search(
            r"\b(refund|policy|policies|cancellation\s+rule|late\s+fee|support\s+hours|verified|female\s+provider|"
            r"payment\s+method|raast|deduct|deducted|overcharg|kat\s*gaye|confirm\s+nahi|unsafe|harass|complaint)\b",
            lower,
        ):
            return "policy_support"

        if re.search(r"\b(pay|payment\s+kar|wallet\s+charge|simulate\s+payment|charge\s+wallet)\b", lower):
            return "simulate_payment"

        if re.search(r"\b(cancel|khatam)\b", lower):
            return "cancel_booking"

        if re.search(r"\b(reschedule|badalna|postpone|change\s+slot|change\s+date)\b", lower):
            return "reschedule_booking"

        if re.search(r"\b(my\s+bookings?|booking\s+history|mer[ia]\s+bookings?|show\s+bookings?)\b", lower):
            return "booking_history"

        if self.health_agent.extract_health_service(text):
            return "health_appointment"

        if self.home_agent.extract_home_service(text):
            return "home_service"

        if re.search(r"^(hi|hello|salam|assalam|hey|aoa)\b", lower.strip()):
            return "greeting"

        # Optional LLM fallback if configured
        llm_res = llm_parse_intent(text)
        if llm_res and llm_res.get("intent"):
            return str(llm_res["intent"])

        return "policy_support" if "?" in text else "home_service"

    def _execute_pending_action(
        self,
        pending: dict[str, Any],
        customer_id: str,
        session_id: str,
        session: dict[str, Any],
    ) -> tuple[dict[str, Any], str]:
        """Execute a previously staged confirmation-gated action in SQLite."""
        action_type = pending.get("type")
        if action_type == "create_booking":
            res = create_booking(
                customer_id=customer_id,
                provider_id=pending["provider_id"],
                service_id=pending["service_id"],
                area=pending["area"],
                scheduled_for=pending["scheduled_for"],
                slot=pending["slot"],
                quoted_price_pkr=pending.get("quoted_price_pkr"),
                confirmed=True,
                session_id=session_id,
                db_path=self.db_path,
            )
            return res, "create_booking"

        if action_type == "cancel_booking":
            res = cancel_booking(
                booking_id=pending["booking_id"],
                customer_id=customer_id,
                confirmed=True,
                db_path=self.db_path,
            )
            return res, "cancel_booking"

        if action_type == "reschedule_booking":
            res = reschedule_booking(
                booking_id=pending["booking_id"],
                customer_id=customer_id,
                new_date=pending["new_date"],
                new_slot=pending["new_slot"],
                confirmed=True,
                db_path=self.db_path,
            )
            return res, "reschedule_booking"

        if action_type == "simulate_payment":
            res = simulate_wallet_charge(
                customer_id=customer_id,
                booking_id=pending["booking_id"],
                amount_pkr=pending["amount_pkr"],
                method=pending.get("method", "Sahulat Wallet"),
                confirmed=True,
                session_id=session_id,
                spending_limit_pkr=session.get("spending_limit_pkr"),
                db_path=self.db_path,
            )
            return res, "simulate_wallet_charge"

        return {"success": False, "status": "unknown_action", "message": "Unknown pending action."}, "none"

    def _booking_category(self, booking_id: str | None) -> str | None:
        if not booking_id:
            return None
        with get_connection(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT s.category FROM bookings b
                JOIN services s ON b.service_id = s.service_id
                WHERE UPPER(b.booking_id) = UPPER(?)
                """,
                (booking_id,),
            ).fetchone()
            return row["category"] if row else None

    def handle_message(
        self,
        session_id: str,
        customer_id: str,
        user_message: str,
        confirm_pending: bool = False,
        cancel_pending: bool = False,
    ) -> AgentResponse:
        """Process one user turn with routing, specialist handoff, guardrails, and tracing."""
        start = time.perf_counter()
        mode_label = get_mode_label()
        clean_msg = sanitize_text(user_message, max_length=2000)

        session = get_or_create_session(
            session_id=session_id,
            customer_id=customer_id,
            db_path=self.db_path,
        )
        save_conversation_message(
            session_id=session_id,
            role="user",
            content=clean_msg,
            agent_name="User",
            db_path=self.db_path,
        )

        # 1. Mandatory safety & scope guardrail
        safety = check_safety_and_scope(clean_msg)
        if not safety["allowed"]:
            elapsed = (time.perf_counter() - start) * 1000.0
            trace_id = log_agent_trace(
                session_id=session_id,
                customer_id=customer_id,
                user_request=clean_msg,
                detected_intent=safety["category"],
                selected_agent=self.name,
                tool_name="safety_guardrail",
                tool_status="blocked",
                error_message=safety["reason"],
                duration_ms=elapsed,
                final_response=safety["message"],
                db_path=self.db_path,
            )
            save_conversation_message(
                session_id=session_id,
                role="assistant",
                content=safety["message"],
                agent_name=self.name,
                metadata={"trace_id": trace_id, "blocked": True},
                db_path=self.db_path,
            )
            return AgentResponse(
                reply=safety["message"],
                intent=safety["category"],
                selected_agent=self.name,
                handoff_chain=[self.name],
                blocked_by_guardrail=True,
                mode=mode_label,
                duration_ms=round(elapsed, 2),
                trace_id=trace_id,
            )

        # 2. Check pending confirmation state vs multi-turn slot filling context
        pending_raw = session.get("pending_action_json") or "{}"
        try:
            pending_state = json.loads(pending_raw)
        except json.JSONDecodeError:
            pending_state = {}

        is_confirmation_pending = bool(pending_state and pending_state.get("type"))
        slot_context = pending_state if pending_state.get("mode") == "slot_filling" else None

        if is_confirmation_pending and (confirm_pending or is_confirmation_message(clean_msg)):
            res, tool_name = self._execute_pending_action(
                pending=pending_state,
                customer_id=customer_id,
                session_id=session_id,
                session=session,
            )
            update_session_state(
                session_id=session_id,
                clear_pending_action=True,
                db_path=self.db_path,
            )
            elapsed = (time.perf_counter() - start) * 1000.0
            agent_owner = pending_state.get("agent", self.name)
            trace_id = log_agent_trace(
                session_id=session_id,
                customer_id=customer_id,
                user_request=clean_msg,
                detected_intent=f"confirm_{pending_state.get('type', 'action')}",
                selected_agent=agent_owner,
                handoff_from=self.name,
                handoff_to=agent_owner,
                tool_name=tool_name,
                tool_args=pending_state,
                tool_status=res.get("status", ""),
                error_message=res.get("error") or "",
                duration_ms=elapsed,
                final_response=res["message"],
                db_path=self.db_path,
            )
            save_conversation_message(
                session_id=session_id,
                role="assistant",
                content=res["message"],
                agent_name=agent_owner,
                metadata={"trace_id": trace_id, "tool": tool_name},
                db_path=self.db_path,
            )
            return AgentResponse(
                reply=res["message"],
                intent=f"confirm_{pending_state.get('type', 'action')}",
                selected_agent=agent_owner,
                handoff_chain=[self.name, agent_owner],
                tools_used=[{"tool": tool_name, "status": res.get("status"), "data": res.get("data")}],
                requires_confirmation=False,
                pending_action=None,
                mode=mode_label,
                duration_ms=round(elapsed, 2),
                trace_id=trace_id,
            )

        if is_confirmation_pending and (cancel_pending or is_rejection_message(clean_msg)):
            update_session_state(
                session_id=session_id,
                clear_pending_action=True,
                db_path=self.db_path,
            )
            msg = "Action cancelled as requested. No booking or payment was processed."
            elapsed = (time.perf_counter() - start) * 1000.0
            trace_id = log_agent_trace(
                session_id=session_id,
                customer_id=customer_id,
                user_request=clean_msg,
                detected_intent="decline_pending_action",
                selected_agent=self.name,
                tool_status="cancelled_by_user",
                duration_ms=elapsed,
                final_response=msg,
                db_path=self.db_path,
            )
            save_conversation_message(
                session_id=session_id,
                role="assistant",
                content=msg,
                agent_name=self.name,
                metadata={"trace_id": trace_id},
                db_path=self.db_path,
            )
            return AgentResponse(
                reply=msg,
                intent="decline_pending_action",
                selected_agent=self.name,
                handoff_chain=[self.name],
                mode=mode_label,
                duration_ms=round(elapsed, 2),
                trace_id=trace_id,
            )

        # 3. Extract entities & persist session area/language preferences
        entities = extract_entities(clean_msg)
        if entities.get("area"):
            session = update_session_state(
                session_id=session_id,
                selected_area=entities["area"],
                preferred_language=entities["language"],
                db_path=self.db_path,
            )

        intent = self._classify_intent(clean_msg, entities)
        # Continue multi-turn slot-filling with the active specialist if user only supplied date/slot/area
        if slot_context and (entities.get("date") or entities.get("slot") or entities.get("area")):
            if slot_context.get("agent") == self.health_agent.name and intent == "home_service":
                intent = "health_appointment"
            elif slot_context.get("agent") == self.home_agent.name and intent == "home_service":
                intent = "home_service"
        else:
            slot_context = None
        tools_used: list[dict[str, Any]] = []
        selected_agent = self.name
        handoff_to = ""
        requires_confirmation = False
        new_pending: dict[str, Any] | None = None
        reply = ""

        # 4. Route to specialist or orchestrator-managed tool
        if intent == "greeting":
            reply = (
                f"Assalam-o-Alaikum! Welcome to **Sahulat AI** ({mode_label}).\n\n"
                "I can help you with:\n"
                "- **Home Services** (Plumber, Electrician, AC Repair, Deep Cleaning, Carpenter, Pest Control)\n"
                "- **Health Appointments** (GP Consultation, Lab Test at Home, Physiotherapy, Dental Check-up)\n"
                "- **My Bookings & Simulated Payments** (Check history, cancel, reschedule, simulate wallet charge)\n"
                "- **Policies & Support** (Refunds, cancellations, pricing, safety escalation)\n\n"
                f"Your current session Karachi area is **{session.get('selected_area')}**."
            )

        elif intent == "booking_history":
            hist = get_booking_history(
                customer_id=customer_id,
                booking_id=entities.get("booking_id"),
                limit=5,
                db_path=self.db_path,
            )
            tools_used.append({"tool": "get_booking_history", "status": hist["status"]})
            bookings = hist["data"].get("bookings", [])
            if not hist["success"]:
                reply = hist["message"]
            elif not bookings:
                reply = f"No bookings found for customer `{customer_id}`."
            else:
                rows_txt = [
                    f"- **{b['booking_id']}**: {b['service_name']} with {b['provider_name']} "
                    f"({b['area']}) on {b['scheduled_for']} {b['slot']} — **{b['status']}** (PKR {b['quoted_price_pkr']:,.0f})"
                    for b in bookings
                ]
                reply = f"Here are your recent bookings for `{customer_id}`:\n" + "\n".join(rows_txt)

        elif intent == "simulate_payment":
            bid = entities.get("booking_id")
            amt = entities.get("amount_pkr")
            method = entities.get("payment_method") or "Sahulat Wallet"
            if not bid or not amt:
                reply = (
                    "To simulate a payment, please specify your **Booking ID** (e.g., B008074) and "
                    "**amount in PKR** (e.g., PKR 1500), plus optional method (Sahulat Wallet, JazzCash, Easypaisa, Raast, Card)."
                )
            else:
                preview = simulate_wallet_charge(
                    customer_id=customer_id,
                    booking_id=bid,
                    amount_pkr=amt,
                    method=method,
                    confirmed=False,
                    session_id=session_id,
                    spending_limit_pkr=session.get("spending_limit_pkr"),
                    db_path=self.db_path,
                )
                tools_used.append({"tool": "simulate_wallet_charge", "status": preview["status"]})
                if preview["status"] == "confirmation_required":
                    requires_confirmation = True
                    new_pending = {
                        "type": "simulate_payment",
                        "agent": self.name,
                        "booking_id": bid,
                        "amount_pkr": amt,
                        "method": method,
                    }
                    reply = (
                        f"**Simulated Payment Confirmation Required**\n"
                        f"- **Booking ID:** {bid}\n"
                        f"- **Amount:** PKR {amt:,.0f}\n"
                        f"- **Method:** {method} *(Simulated only — no real bank charge)*\n"
                        f"- **Session Spending Limit:** PKR {session.get('spending_limit_pkr', 10000):,.0f} "
                        f"(Spent so far: PKR {session.get('total_spent_pkr', 0):,.0f})\n\n"
                        "Reply **Yes / Confirm** to process this simulated payment, or **No** to cancel."
                    )
                else:
                    reply = preview["message"]

        elif intent in ("cancel_booking", "reschedule_booking"):
            cat = self._booking_category(entities.get("booking_id"))
            if cat == "Health" or self.health_agent.extract_health_service(clean_msg):
                selected_agent = self.health_agent.name
                handoff_to = self.health_agent.name
                out = self.health_agent.handle(
                    clean_msg, customer_id, session, entities, intent, db_path=self.db_path
                )
            else:
                selected_agent = self.home_agent.name
                handoff_to = self.home_agent.name
                out = self.home_agent.handle(
                    clean_msg, customer_id, session, entities, intent, db_path=self.db_path
                )
            reply = out["reply"]
            tools_used = out["tools_used"]
            requires_confirmation = out["requires_confirmation"]
            new_pending = out["pending_action"]

        elif intent == "health_appointment":
            selected_agent = self.health_agent.name
            handoff_to = self.health_agent.name
            out = self.health_agent.handle(
                clean_msg,
                customer_id,
                session,
                entities,
                intent,
                slot_context=slot_context,
                db_path=self.db_path,
            )
            reply = out["reply"]
            tools_used = out["tools_used"]
            requires_confirmation = out["requires_confirmation"]
            new_pending = out["pending_action"]

        elif intent == "home_service":
            selected_agent = self.home_agent.name
            handoff_to = self.home_agent.name
            out = self.home_agent.handle(
                clean_msg,
                customer_id,
                session,
                entities,
                intent,
                slot_context=slot_context,
                db_path=self.db_path,
            )
            reply = out["reply"]
            tools_used = out["tools_used"]
            requires_confirmation = out["requires_confirmation"]
            new_pending = out["pending_action"]

        else:
            selected_agent = self.policy_agent.name
            handoff_to = self.policy_agent.name
            out = self.policy_agent.handle(
                clean_msg, customer_id, session, entities, intent, db_path=self.db_path
            )
            reply = out["reply"]
            tools_used = out["tools_used"]
            requires_confirmation = out["requires_confirmation"]
            new_pending = out["pending_action"]

        # Persist pending confirmation state & active agent in SQLite
        update_session_state(
            session_id=session_id,
            active_agent=selected_agent,
            pending_action=new_pending if new_pending else {},
            db_path=self.db_path,
        )

        # Optional LLM polish (never runs if key unavailable; preserves all grounded facts)
        reply = llm_polish_reply(
            reply,
            clean_msg,
            selected_agent,
            preferred_language=entities.get("language", "English"),
        )

        elapsed = (time.perf_counter() - start) * 1000.0
        primary_tool = tools_used[-1]["tool"] if tools_used else ""
        primary_status = tools_used[-1]["status"] if tools_used else "ok"
        trace_id = log_agent_trace(
            session_id=session_id,
            customer_id=customer_id,
            user_request=clean_msg,
            detected_intent=intent,
            selected_agent=selected_agent,
            handoff_from=self.name if handoff_to else "",
            handoff_to=handoff_to,
            tool_name=primary_tool,
            tool_args=entities,
            tool_status=primary_status,
            duration_ms=elapsed,
            final_response=reply,
            db_path=self.db_path,
        )

        save_conversation_message(
            session_id=session_id,
            role="assistant",
            content=reply,
            agent_name=selected_agent,
            metadata={
                "trace_id": trace_id,
                "intent": intent,
                "tools_used": tools_used,
                "requires_confirmation": requires_confirmation,
            },
            db_path=self.db_path,
        )

        handoff_chain = [self.name] if not handoff_to else [self.name, handoff_to]
        return AgentResponse(
            reply=reply,
            intent=intent,
            selected_agent=selected_agent,
            handoff_chain=handoff_chain,
            tools_used=tools_used,
            requires_confirmation=requires_confirmation,
            pending_action=new_pending,
            mode=mode_label,
            duration_ms=round(elapsed, 2),
            trace_id=trace_id,
        )
