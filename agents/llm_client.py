"""Optional OpenAI LLM integration with transparent deterministic Demo Mode fallback."""

from __future__ import annotations

import json
import os
from typing import Any

from dotenv import load_dotenv

load_dotenv()


def is_llm_configured() -> bool:
    """Return True only if a non-empty OPENAI_API_KEY is available in the environment."""
    key = os.getenv("OPENAI_API_KEY", "").strip()
    return bool(key and not key.startswith("your_") and key != "sk-...")


def get_mode_label() -> str:
    """Return human-readable active intelligence mode label."""
    if is_llm_configured():
        model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        return f"Live LLM Mode ({model})"
    return "Demo Mode (Deterministic Bilingual Engine)"


def llm_parse_intent(user_message: str, context_summary: str = "") -> dict[str, Any] | None:
    """Use OpenAI API (when configured) to extract intent and entities; returns None in Demo Mode."""
    if not is_llm_configured():
        return None
    try:
        from openai import OpenAI

        base_url = os.getenv("OPENAI_BASE_URL", "").strip() or None
        client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"), base_url=base_url)
        model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

        system_prompt = (
            "You are the intent classifier for Sahulat AI, a Karachi multi-agent service concierge. "
            "Support English and Roman Urdu. Return ONLY valid JSON with keys: "
            "intent (one of: home_service, health_appointment, policy_support, cancel_booking, "
            "reschedule_booking, booking_history, simulate_payment, greeting, out_of_scope), "
            "service_query (string or null), area (Karachi area or null), date (YYYY-MM-DD or null), "
            "slot (HH:MM or null), booking_id (e.g. B000123 or null), provider_id (e.g. P0001 or null), "
            "amount_pkr (number or null), payment_method (string or null), language ('English' or 'Roman Urdu')."
        )
        resp = client.chat.completions.create(
            model=model,
            temperature=0.0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": f"Context: {context_summary}\nUser message: {user_message}",
                },
            ],
            timeout=10.0,
        )
        content = resp.choices[0].message.content or "{}"
        return json.loads(content)
    except Exception:
        return None


def llm_polish_reply(
    draft_reply: str,
    user_message: str,
    agent_name: str,
    preferred_language: str = "English",
) -> str:
    """Optionally polish a grounded tool-based response using OpenAI without altering facts."""
    if not is_llm_configured():
        return draft_reply
    try:
        from openai import OpenAI

        base_url = os.getenv("OPENAI_BASE_URL", "").strip() or None
        client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"), base_url=base_url)
        model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

        resp = client.chat.completions.create(
            model=model,
            temperature=0.2,
            messages=[
                {
                    "role": "system",
                    "content": (
                        f"You are {agent_name} in Sahulat AI. Rewrite the draft response clearly and politely "
                        f"matching the user's language ({preferred_language}, English or Roman Urdu). "
                        "CRITICAL: Do NOT alter any IDs, prices, dates, slots, policy facts, or confirmation prompts."
                    ),
                },
                {
                    "role": "user",
                    "content": f"User said: {user_message}\n\nGrounded draft:\n{draft_reply}",
                },
            ],
            timeout=10.0,
        )
        polished = (resp.choices[0].message.content or "").strip()
        return polished or draft_reply
    except Exception:
        return draft_reply
