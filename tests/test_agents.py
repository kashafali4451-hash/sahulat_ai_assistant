"""Automated tests for multi-agent routing, policy grounding, safety guardrails, and persistence."""

from __future__ import annotations

from pathlib import Path

from agents.orchestrator import OrchestratorAgent
from database.db import get_agent_traces, get_conversation_messages
from tools.policy_retrieval import create_support_ticket, retrieve_policy


def test_orchestrator_routing_and_pii_redaction(seeded_db: Path) -> None:
    orch = OrchestratorAgent(db_path=seeded_db)

    r_home = orch.handle_message(
        "TEST-A1",
        "C00001",
        "Find an electrician in Gulshan-e-Iqbal. Call me on 0300-1234567 or test@example.pk",
    )
    assert r_home.selected_agent == "HomeServicesAgent"
    assert "Gulshan-e-Iqbal" in r_home.reply

    # Verify PII redacted in SQLite agent_traces
    traces = get_agent_traces(limit=5, session_id="TEST-A1", db_path=seeded_db)
    assert len(traces) == 1
    assert "0300-1234567" not in traces[0]["redacted_request"]
    assert "test@example.pk" not in traces[0]["redacted_request"]
    assert "[REDACTED_PHONE]" in traces[0]["redacted_request"]
    assert "[REDACTED_EMAIL]" in traces[0]["redacted_request"]


def test_health_and_safety_guardrails(seeded_db: Path) -> None:
    orch = OrchestratorAgent(db_path=seeded_db)

    r_health = orch.handle_message("TEST-A2", "C00002", "Doctor appointment chahiye DHA mein.")
    assert r_health.selected_agent == "HealthAppointmentsAgent"
    assert "GP Consultation" in r_health.reply

    r_diag = orch.handle_message("TEST-A2", "C00002", "Please diagnose my chest pain and prescribe medicine.")
    assert r_diag.blocked_by_guardrail is True
    assert r_diag.intent == "medical_safety"


def test_policy_and_urgent_ticket_escalation(seeded_db: Path) -> None:
    pol = retrieve_policy("What happens if payment was deducted but failed?")
    assert pol["success"] is True
    assert any("auto-reversed within 24 hours" in s["text"] for s in pol["data"]["sections"])

    tkt = create_support_ticket(
        customer_id="C00003",
        subject="Provider harassment complaint",
        description="The provider behaved in an unsafe and threatening manner.",
        category="Safety",
        db_path=seeded_db,
    )
    assert tkt["success"] is True
    assert tkt["data"]["escalated_to_human"] is True
    assert tkt["data"]["priority"] == "URGENT"


def test_conversation_persistence_across_restart(seeded_db: Path) -> None:
    orch1 = OrchestratorAgent(db_path=seeded_db)
    orch1.handle_message("TEST-PERSIST", "C00004", "What is your refund policy?")

    # Simulate app restart with new OrchestratorAgent instance
    orch2 = OrchestratorAgent(db_path=seeded_db)
    msgs = get_conversation_messages("TEST-PERSIST", db_path=seeded_db)
    assert len(msgs) == 2
    assert msgs[0]["role"] == "user"
    assert msgs[1]["agent_name"] == "PolicySupportAgent"
    r2 = orch2.handle_message("TEST-PERSIST", "C00004", "Find a plumber in Clifton")
    assert r2.selected_agent == "HomeServicesAgent"


def test_roman_urdu_and_cancel_intent_priority(seeded_db: Path) -> None:
    orch = OrchestratorAgent(db_path=seeded_db)
    r_cancel = orch.handle_message("TEST-RU", "C00004", "Meri booking cancel karni hai.")
    assert r_cancel.intent == "cancel_booking"
    assert r_cancel.selected_agent == "HomeServicesAgent"

    r_pay_issue = orch.handle_message(
        "TEST-RU", "C00004", "Mera payment deduct ho gaya lekin booking confirm nahi hui."
    )
    assert r_pay_issue.intent == "policy_support"
    assert r_pay_issue.selected_agent == "PolicySupportAgent"
    assert "auto-reversed within 24 hours" in r_pay_issue.reply


def test_multi_turn_slot_filling_booking(seeded_db: Path) -> None:
    from tools.availability import check_availability
    from utils.data_loader import load_bookings_lookup_df, load_providers_json

    assert len(load_providers_json()) == 180
    assert len(load_bookings_lookup_df()) >= 50

    slot = check_availability(service_query="Plumber", area="Gulshan-e-Iqbal", limit=1, db_path=seeded_db)["data"]["slots"][0]
    orch = OrchestratorAgent(db_path=seeded_db)

    t1 = orch.handle_message("TEST-MULTI", "C00008", "Mujhe Karachi mein plumber book karwana hai.")
    assert t1.selected_agent == "HomeServicesAgent"
    assert t1.requires_confirmation is False

    # User supplies only area, date, and slot without repeating 'plumber' or 'book'
    t2 = orch.handle_message("TEST-MULTI", "C00008", f"Gulshan-e-Iqbal, {slot['date']} at {slot['slot']}")
    assert t2.selected_agent == "HomeServicesAgent"
    assert t2.requires_confirmation is True

    t3 = orch.handle_message("TEST-MULTI", "C00008", "Yes, confirm")
    assert "confirmed" in t3.reply.lower()
