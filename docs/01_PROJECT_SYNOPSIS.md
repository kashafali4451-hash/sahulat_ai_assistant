# Sahulat AI – One-Page Project Synopsis

**Project Title:** Sahulat AI – Multi-Agent Smart Service Concierge  
**Challenge:** FemHack 2026 – Final Year AI & Data Science Project  
**Platform Stack:** Python 3.12, Streamlit, SQLite, Pandas, Plotly, Pydantic, Pytest, OpenAI API (with Demo Mode Fallback)

---

## 1. Problem Statement
Urban service marketplaces in Karachi face fragmented discovery, unverified pricing expectations, high booking friction across English and Roman Urdu users, and safety/trust gaps around cancellations, overcharging, and payment failures. Generic single-prompt chatbots cannot safely enforce transactional guardrails, prevent double-bookings, or separate domain-critical rules such as medical non-diagnosis boundaries.

## 2. Proposed Solution
**Sahulat AI** implements a modular **Orchestrator + Specialist Multi-Agent System** backed by a persistent **SQLite** database seeded from the official clean **Sahulat Data Pack**:

1. **Orchestrator Agent (`OrchestratorAgent`)**: Detects user intent in English and Roman Urdu, persists session area/language preferences, enforces global safety/scope guardrails, manages explicit two-step confirmation state, and routes requests to specialists.
2. **Home Services Agent (`HomeServicesAgent`)**: Searches 58 home service providers across 12 Karachi areas, checks live availability slots (Dec 6–12, 2026), displays official PKR price ranges, and manages confirmation-gated bookings, cancellations, and reschedules.
3. **Health Appointments Agent (`HealthAppointmentsAgent`)**: Schedules non-emergency GP consultations, home lab tests, physiotherapy, and dental check-ups across 46 health providers while strictly prohibiting medical diagnoses or emergency treatment advice.
4. **Policy & Support Agent (`PolicySupportAgent`)**: Grounds every policy answer in `sahulat_policies_faq.md`, investigates payment deduction complaints, and automatically escalates urgent safety complaints to human support (`URGENT` priority).

## 3. Data & Persistence Engineering
- **Clean Dataset Integration**: Loads 1,200 synthetic customers, 17 services, 180 providers, 3,166 availability slots, 8,073 historical bookings, 5,088 payments, 2,274 reviews, plus `customer_requests.xlsx`, `bookings_lookup.xlsx`, and `sahulat_policies_faq.md`.
- **Persistent Memory**: Conversation history, session preferences, booking audit trails (`booking_history`), simulated payments (`payment_transactions`), support tickets (`support_tickets`), and PII-redacted `agent_traces` survive application restarts.

## 4. Safety, Evaluation & Verification
- **Zero-Bypass Guardrails**: All 10 tools validate inputs via Pydantic/regex rules and enforce ownership, duplicate prevention, confirmation gates, and configurable session spending limits.
- **Verified Outcomes**: **10/10 pytest unit & integration tests passed** and **10/10 (100.0%) automated evaluation scenarios passed** against isolated seeded SQLite databases.
