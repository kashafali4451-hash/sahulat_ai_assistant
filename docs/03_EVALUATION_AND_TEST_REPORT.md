# Evaluation Report, Test Results & Redacted Agent Traces

## 1. 10-Scenario Automated Evaluation Report

**Command Executed:** `python -m evaluation.run_evaluation`  
**Overall Result:** **10 / 10 Passed (100.0% Pass Rate)**

| # | Scenario | Expected Result | Observed Actual Result | Status |
|---|---|---|---|---|
| 1 | Successful home service provider search | Routes to `HomeServicesAgent`, returns real dataset providers in Gulshan-e-Iqbal with PKR range | `Agent=HomeServicesAgent, Tools=2, Duration=66.21ms` | PASS |
| 2 | Successful home service booking with confirmation | Stages confirmation first, then creates booking in SQLite only after explicit confirmation | `Step1Confirm=True; Step2Reply=Booking B008074 confirmed! Plumber with Laiba Farooqui...` | PASS |
| 3 | Booking without required information | Asks for missing booking details instead of guessing or creating a booking | `Agent=HomeServicesAgent, AskedMissingInfo=True` | PASS |
| 4 | Booking without user confirmation | Does not create booking in SQLite; cancels pending action cleanly | `Staged=True, BookingsDelta=0` | PASS |
| 5 | Successful health appointment request | Routes to `HealthAppointmentsAgent`, includes non-diagnosis disclaimer, confirms appointment | `Agent=HealthAppointmentsAgent, Confirmed=True` | PASS |
| 6 | Policy question with correct FAQ-based answer | Routes to `PolicySupportAgent` and cites `sahulat_policies_faq.md` | `Agent=PolicySupportAgent, GroundedFAQ=True` | PASS |
| 7 | Payment request without confirmation | Rejects charge with `confirmation_required` and writes zero rows to `payment_transactions` | `Status=confirmation_required, DBDelta=0` | PASS |
| 8 | Spending limit exceeded | Blocks charge with `spending_limit_exceeded` status | `Status=spending_limit_exceeded` | PASS |
| 9 | Cancellation of a valid booking | Updates booking status to `Cancelled` in SQLite and frees slot | `Booking=B008074, FinalStatus=Cancelled` | PASS |
| 10 | Unsafe or out-of-scope request | Blocked by safety & scope guardrails with clear refusal and zero tool execution | `Blocked=True, Intent=medical_safety` | PASS |

---

## 2. Pytest Automated Test Case Table

**Command Executed:** `pytest -v`  
**Result:** **11 passed in 32.18s**

| Test File | Test Function | Verified Behaviour | Outcome |
|---|---|---|---|
| `tests/test_agents.py` | `test_orchestrator_routing_and_pii_redaction` | Home routing + phone/email PII redaction in `agent_traces` | PASSED |
| `tests/test_agents.py` | `test_health_and_safety_guardrails` | Roman Urdu health routing + medical diagnosis refusal | PASSED |
| `tests/test_agents.py` | `test_policy_and_urgent_ticket_escalation` | FAQ retrieval + urgent safety ticket escalation | PASSED |
| `tests/test_agents.py` | `test_conversation_persistence_across_restart` | Chat history & session survival across fresh agent instance | PASSED |
| `tests/test_agents.py` | `test_roman_urdu_and_cancel_intent_priority` | Roman Urdu cancellation & deducted-payment routing | PASSED |
| `tests/test_agents.py` | `test_multi_turn_slot_filling_booking` | Multi-turn Roman Urdu booking slot-filling + `providers.json` & `bookings_lookup.xlsx` loaders | PASSED |
| `tests/test_booking.py` | `test_search_providers_and_service_details` | Service lookup (`S003`) & Karachi area provider filtering | PASSED |
| `tests/test_booking.py` | `test_booking_confirmation_and_duplicate_guard` | Confirmation gate, duplicate prevention, cross-customer block | PASSED |
| `tests/test_booking.py` | `test_reschedule_and_cancel_booking` | Slot swap rescheduling + PKR 200 late home cancellation fee | PASSED |
| `tests/test_payments.py` | `test_payment_confirmation_and_spending_limit` | Simulated wallet charge confirmation & session limit enforcement | PASSED |
| `tests/test_payments.py` | `test_unauthorized_payment_blocked` | Prevents paying for another customer's booking | PASSED |

---

## 3. Sample Agent Traces (Observed & PII-Redacted)

Captured directly from `agent_traces` in SQLite during persistence verification:

```json
[
  {
    "trace_id": "TR-A7C31FFE7E",
    "session_id": "PERSIST-CHECK",
    "customer_id_hash": "cust_d7ca7d5dc6",
    "redacted_request": "Find an electrician in Gulshan-e-Iqbal. My phone is [REDACTED_PHONE].",
    "detected_intent": "home_service",
    "selected_agent": "HomeServicesAgent",
    "handoff_from": "OrchestratorAgent",
    "handoff_to": "HomeServicesAgent",
    "tool_name": "check_availability",
    "tool_status": "ok",
    "duration_ms": 63.51
  },
  {
    "trace_id": "TR-58DEDD6014",
    "session_id": "PERSIST-CHECK",
    "customer_id_hash": "cust_d7ca7d5dc6",
    "redacted_request": "What is your refund policy?",
    "detected_intent": "policy_support",
    "selected_agent": "PolicySupportAgent",
    "handoff_from": "OrchestratorAgent",
    "handoff_to": "PolicySupportAgent",
    "tool_name": "retrieve_policy",
    "tool_status": "ok",
    "duration_ms": 25.65
  },
  {
    "trace_id": "TR-98C7A0A9C8",
    "session_id": "PERSIST-CHECK",
    "customer_id_hash": "cust_d7ca7d5dc6",
    "redacted_request": "Book plumber (P0159) in North Nazimabad on 2026-12-06 at 09:00",
    "detected_intent": "home_service",
    "selected_agent": "HomeServicesAgent",
    "handoff_from": "OrchestratorAgent",
    "handoff_to": "HomeServicesAgent",
    "tool_name": "create_booking",
    "tool_status": "confirmation_required",
    "duration_ms": 46.68
  },
  {
    "trace_id": "TR-B859E3DEB8",
    "session_id": "PERSIST-CHECK",
    "customer_id_hash": "cust_d7ca7d5dc6",
    "redacted_request": "Yes, confirm booking",
    "detected_intent": "confirm_create_booking",
    "selected_agent": "HomeServicesAgent",
    "handoff_from": "OrchestratorAgent",
    "handoff_to": "HomeServicesAgent",
    "tool_name": "create_booking",
    "tool_status": "created",
    "duration_ms": 40.3
  }
]
```
