"""SQLite database initialization, seeding, and session/trace persistence helpers."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from utils.data_loader import (
    load_bookings_df,
    load_customers_df,
    load_payments_df,
    load_provider_availability_df,
    load_providers_df,
    load_reviews_df,
    load_services_df,
)
from utils.logger import get_logger
from utils.security import hash_customer_id, redact_dict, redact_pii

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
_logger = get_logger("sahulat_ai.db")


def get_db_path(db_path: str | Path | None = None) -> Path:
    """Resolve SQLite database path from argument, env var, or default."""
    if db_path:
        return Path(db_path)
    env_path = os.getenv("SAHULAT_DB_PATH")
    if env_path:
        p = Path(env_path)
        return p if p.is_absolute() else _PROJECT_ROOT / p
    return _PROJECT_ROOT / "database" / "sahulat.db"


@contextmanager
def get_connection(db_path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection with row_factory=sqlite3.Row and foreign keys enabled."""
    path = get_db_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def init_db(
    db_path: str | Path | None = None,
    data_dir: str | Path | None = None,
    force_reseed: bool = False,
) -> Path:
    """Create schema if missing and seed clean Sahulat dataset if database is empty."""
    path = get_db_path(db_path)
    schema_sql = _SCHEMA_PATH.read_text(encoding="utf-8")

    with get_connection(path) as conn:
        conn.executescript(schema_sql)
        cur = conn.execute("SELECT COUNT(*) AS cnt FROM customers")
        count = cur.fetchone()["cnt"]
        if count > 0 and not force_reseed:
            return path

        if force_reseed:
            for tbl in (
                "agent_traces",
                "support_tickets",
                "payment_transactions",
                "booking_history",
                "conversation_messages",
                "conversation_sessions",
                "reviews",
                "bookings",
                "provider_availability",
                "providers",
                "services",
                "customers",
            ):
                conn.execute(f"DELETE FROM {tbl}")

        customers_df = load_customers_df(data_dir)
        services_df = load_services_df(data_dir)
        providers_df = load_providers_df(data_dir)
        availability_df = load_provider_availability_df(data_dir)
        bookings_df = load_bookings_df(data_dir)
        payments_df = load_payments_df(data_dir)
        reviews_df = load_reviews_df(data_dir)

        conn.executemany(
            """
            INSERT INTO customers (
                customer_id, full_name, gender, email, phone, area, city, signup_date, preferred_language
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    row["customer_id"],
                    row["full_name"],
                    row["gender"],
                    row["email"],
                    row["phone"],
                    row["area"],
                    row["city"],
                    row["signup_date"],
                    row["preferred_language"],
                )
                for _, row in customers_df.iterrows()
            ],
        )

        conn.executemany(
            """
            INSERT INTO services (service_id, category, service_name, min_price_pkr, max_price_pkr)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (
                    row["service_id"],
                    row["category"],
                    row["service_name"],
                    float(row["min_price_pkr"]),
                    float(row["max_price_pkr"]),
                )
                for _, row in services_df.iterrows()
            ],
        )

        conn.executemany(
            """
            INSERT INTO providers (
                provider_id, provider_name, service_id, category, areas_served,
                rating_avg, years_experience, verified, joined_date
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    row["provider_id"],
                    row["provider_name"],
                    row["service_id"],
                    row["category"],
                    row["areas_served"],
                    float(row["rating_avg"]),
                    int(row["years_experience"]),
                    1 if bool(row["verified"]) else 0,
                    row["joined_date"],
                )
                for _, row in providers_df.iterrows()
            ],
        )

        conn.executemany(
            """
            INSERT INTO provider_availability (provider_id, date, slot, is_booked)
            VALUES (?, ?, ?, 0)
            """,
            [
                (row["provider_id"], row["date"], row["slot"])
                for _, row in availability_df.iterrows()
            ],
        )

        conn.executemany(
            """
            INSERT INTO bookings (
                booking_id, customer_id, provider_id, service_id, area,
                booked_at, scheduled_for, slot, status, quoted_price_pkr, channel, notes, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, '', ?)
            """,
            [
                (
                    row["booking_id"],
                    row["customer_id"],
                    row["provider_id"],
                    row["service_id"],
                    row["area"],
                    row["booked_at"],
                    row["scheduled_for"],
                    row["status"],
                    float(row["quoted_price_pkr"]),
                    row["channel"],
                    row["booked_at"],
                )
                for _, row in bookings_df.iterrows()
            ],
        )

        # Map booking_id -> customer_id for payments seeding
        booking_customer_map = dict(
            zip(bookings_df["booking_id"], bookings_df["customer_id"])
        )

        conn.executemany(
            """
            INSERT INTO payment_transactions (
                payment_id, booking_id, customer_id, session_id, method,
                amount_pkr, status, paid_at, is_flagged_fraud, confirmed_by_user, simulated, notes
            ) VALUES (?, ?, ?, NULL, ?, ?, 'Completed', ?, ?, 1, 0, 'Seeded from Sahulat Data Pack')
            """,
            [
                (
                    row["payment_id"],
                    row["booking_id"],
                    booking_customer_map.get(row["booking_id"], "C00001"),
                    row["method"],
                    float(row["amount_pkr"]),
                    row["paid_at"],
                    int(row["is_flagged_fraud"]),
                )
                for _, row in payments_df.iterrows()
            ],
        )

        conn.executemany(
            """
            INSERT INTO reviews (review_id, booking_id, rating, comment, reviewed_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (
                    row["review_id"],
                    row["booking_id"],
                    int(row["rating"]),
                    "" if str(row["comment"]) == "nan" else str(row["comment"]),
                    row["reviewed_at"],
                )
                for _, row in reviews_df.iterrows()
            ],
        )

        _logger.info(
            "Database seeded: %d customers, %d providers, %d bookings, %d availability slots",
            len(customers_df),
            len(providers_df),
            len(bookings_df),
            len(availability_df),
        )
    return path


def get_or_create_session(
    session_id: str,
    customer_id: str = "C00001",
    spending_limit_pkr: float | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Fetch an existing conversation session or create a new one grounded in customer profile."""
    if spending_limit_pkr is None:
        spending_limit_pkr = float(os.getenv("SAHULAT_DEFAULT_SPENDING_LIMIT_PKR", "10000"))

    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM conversation_sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        if row:
            return dict(row)

        cust = conn.execute(
            "SELECT customer_id, area, preferred_language FROM customers WHERE customer_id = ?",
            (customer_id,),
        ).fetchone()
        if not cust:
            cust = conn.execute(
                "SELECT customer_id, area, preferred_language FROM customers LIMIT 1"
            ).fetchone()
            customer_id = cust["customer_id"] if cust else "C00001"

        area = cust["area"] if cust else "Gulshan-e-Iqbal"
        lang = cust["preferred_language"] if cust else "English"
        now = _now_iso()
        conn.execute(
            """
            INSERT INTO conversation_sessions (
                session_id, customer_id, selected_area, preferred_language,
                spending_limit_pkr, total_spent_pkr, active_agent, pending_action_json,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 0.0, 'OrchestratorAgent', '{}', ?, ?)
            """,
            (session_id, customer_id, area, lang, spending_limit_pkr, now, now),
        )
        row = conn.execute(
            "SELECT * FROM conversation_sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        return dict(row)


def update_session_state(
    session_id: str,
    selected_area: str | None = None,
    preferred_language: str | None = None,
    spending_limit_pkr: float | None = None,
    active_agent: str | None = None,
    pending_action: dict[str, Any] | None = None,
    clear_pending_action: bool = False,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Update persistent session preferences, active agent, or pending confirmation state."""
    with get_connection(db_path) as conn:
        updates: list[str] = ["updated_at = ?"]
        params: list[Any] = [_now_iso()]

        if selected_area is not None:
            updates.append("selected_area = ?")
            params.append(selected_area)
        if preferred_language is not None:
            updates.append("preferred_language = ?")
            params.append(preferred_language)
        if spending_limit_pkr is not None:
            updates.append("spending_limit_pkr = ?")
            params.append(float(spending_limit_pkr))
        if active_agent is not None:
            updates.append("active_agent = ?")
            params.append(active_agent)
        if clear_pending_action:
            updates.append("pending_action_json = ?")
            params.append("{}")
        elif pending_action is not None:
            updates.append("pending_action_json = ?")
            params.append(json.dumps(pending_action))

        params.append(session_id)
        conn.execute(
            f"UPDATE conversation_sessions SET {', '.join(updates)} WHERE session_id = ?",
            params,
        )
        row = conn.execute(
            "SELECT * FROM conversation_sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        return dict(row) if row else {}


def save_conversation_message(
    session_id: str,
    role: str,
    content: str,
    agent_name: str = "",
    metadata: dict[str, Any] | None = None,
    db_path: str | Path | None = None,
) -> None:
    """Persist a chat turn in SQLite so history survives restarts."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO conversation_messages (session_id, role, agent_name, content, metadata_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                role,
                agent_name,
                content,
                json.dumps(metadata or {}),
                _now_iso(),
            ),
        )


def get_conversation_messages(
    session_id: str,
    limit: int = 50,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Retrieve chronological chat messages for a session."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT message_id, session_id, role, agent_name, content, metadata_json, created_at
            FROM conversation_messages
            WHERE session_id = ?
            ORDER BY message_id ASC
            LIMIT ?
            """,
            (session_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def log_agent_trace(
    session_id: str | None,
    customer_id: str | None,
    user_request: str,
    detected_intent: str,
    selected_agent: str,
    handoff_from: str = "",
    handoff_to: str = "",
    tool_name: str = "",
    tool_args: dict[str, Any] | None = None,
    tool_status: str = "",
    error_message: str = "",
    duration_ms: float = 0.0,
    final_response: str = "",
    db_path: str | Path | None = None,
) -> str:
    """Persist a PII-redacted agent trace row to SQLite and the rotating log file."""
    trace_id = f"TR-{uuid.uuid4().hex[:10].upper()}"
    cid_hash = hash_customer_id(customer_id)
    redacted_req = redact_pii(user_request)
    redacted_args = json.dumps(redact_dict(tool_args))
    redacted_resp = redact_pii(final_response)[:800]
    redacted_err = redact_pii(error_message)

    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO agent_traces (
                trace_id, session_id, customer_id_hash, redacted_request,
                detected_intent, selected_agent, handoff_from, handoff_to,
                tool_name, tool_args_redacted, tool_status, error_message,
                duration_ms, final_response, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trace_id,
                session_id or "",
                cid_hash,
                redacted_req,
                detected_intent,
                selected_agent,
                handoff_from,
                handoff_to,
                tool_name,
                redacted_args,
                tool_status,
                redacted_err,
                round(float(duration_ms), 2),
                redacted_resp,
                _now_iso(),
            ),
        )

    _logger.info(
        "trace=%s cust=%s intent=%s agent=%s handoff=%s->%s tool=%s status=%s duration_ms=%.2f req=%s",
        trace_id,
        cid_hash,
        detected_intent,
        selected_agent,
        handoff_from or "none",
        handoff_to or "none",
        tool_name or "none",
        tool_status or "none",
        duration_ms,
        redacted_req,
    )
    return trace_id


def get_agent_traces(
    limit: int = 100,
    session_id: str | None = None,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Retrieve recent PII-redacted agent traces."""
    with get_connection(db_path) as conn:
        if session_id:
            rows = conn.execute(
                "SELECT * FROM agent_traces WHERE session_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (session_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM agent_traces ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]


def get_synthetic_customers(
    limit: int = 50,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Return synthetic customer profiles for demo selector (masks direct phone/email in UI label)."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT customer_id, full_name, gender, area, city, preferred_language
            FROM customers
            ORDER BY customer_id ASC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
