# Architecture Diagram & Database Schema Documentation

## 1. Multi-Agent System Architecture

```mermaid
flowchart TD
    UI["Streamlit 8-Page Frontend (app.py)"] --> Guard["Input Sanitizer & Safety/Scope Guardrail"]
    Guard -->|Blocked| BlockResp["Refusal Response + Redacted Trace"]
    Guard -->|Allowed| Orch["OrchestratorAgent (Intent, Memory, Confirmation Gate)"]

    Orch -->|Home Service / Cancel / Reschedule| Home["HomeServicesAgent"]
    Orch -->|Health Appointment| Health["HealthAppointmentsAgent"]
    Orch -->|Policy / Payment Dispute / Safety| Policy["PolicySupportAgent"]

    Home --> Tools["Verified Python Tools Layer"]
    Health --> Tools
    Policy --> Tools
    Orch -->|History / Simulated Payment| Tools

    Tools --> DB[("SQLite Persistent DB (database/sahulat.db)")]
    Tools --> FAQ["sahulat_policies_faq.md"]
    Orch --> Trace["PII-Redacted Logger & agent_traces"]
    Orch -.->|Optional when OPENAI_API_KEY set| LLM["OpenAI API / Demo Mode Fallback"]
```

---

## 2. Database Schema Documentation (`database/schema.sql`)

All relationships preserve official Sahulat Data Pack keys (`customer_id`, `provider_id`, `service_id`, `booking_id`).

| Table | Primary Key | Foreign Keys | Purpose |
|---|---|---|---|
| `customers` | `customer_id` | — | Synthetic Karachi customer profiles (`1,200` seeded rows) |
| `services` | `service_id` | — | Service catalogue (`17` services) with `min_price_pkr` and `max_price_pkr` |
| `providers` | `provider_id` | `service_id -> services` | `180` providers with `areas_served`, `rating_avg`, `years_experience`, `verified` |
| `provider_availability` | `availability_id` | `provider_id -> providers` | `3,166` Dec 6–12, 2026 slots with `is_booked` flag preventing double-booking |
| `bookings` | `booking_id` | `customer_id`, `provider_id`, `service_id` | `8,073` historical + live user bookings with status, slot, area, price |
| `reviews` | `review_id` | `booking_id -> bookings` | `2,274` customer ratings and English/Roman Urdu comments |
| `conversation_sessions` | `session_id` | `customer_id -> customers` | Persistent session area, language, spending limit, total spent, pending confirmation JSON |
| `conversation_messages` | `message_id` | `session_id -> conversation_sessions` | Full turn-by-turn chat history surviving app restarts |
| `booking_history` | `history_id` | `booking_id`, `customer_id` | Audit log of `CREATED`, `CANCELLED`, and `RESCHEDULED` events |
| `payment_transactions` | `payment_id` | `booking_id`, `customer_id` | `5,088` historical payments + simulated wallet/payment charges (`simulated=1`) |
| `support_tickets` | `ticket_id` | `customer_id -> customers` | Customer support tickets with automatic `URGENT` safety escalation |
| `agent_traces` | `trace_id` | — | PII-redacted execution traces (hashed customer ID, intent, agent, handoff, tool, latency ms) |
