"""Sahulat AI - Smart Service Concierge (FemHack 2026).

Complete Streamlit multi-page application wired to SQLite, tools, and multi-agent orchestrator.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st
from dotenv import load_dotenv

from agents.llm_client import get_mode_label
from agents.orchestrator import OrchestratorAgent
from database.db import (
    get_agent_traces,
    get_connection,
    get_conversation_messages,
    get_or_create_session,
    get_synthetic_customers,
    init_db,
    update_session_state,
)
from tools.availability import check_availability
from tools.booking import (
    cancel_booking,
    create_booking,
    get_booking_history,
    reschedule_booking,
)
from tools.payments import ACCEPTED_PAYMENT_METHODS, simulate_wallet_charge
from tools.policy_retrieval import create_support_ticket, retrieve_policy
from tools.provider_search import get_service_details, search_providers
from utils.data_loader import (
    load_bookings_lookup_df,
    load_customer_requests_df,
    load_policy_sections,
    load_providers_json,
)
from utils.security import KARACHI_AREAS

load_dotenv()

st.set_page_config(
    page_title="Sahulat AI – Smart Service Concierge",
    page_icon="🟢",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Clean White & Green Theme Styling
st.markdown(
    """
    <style>
    .stApp {
        background-color: #FFFFFF;
        color: #112A22;
    }
    section[data-testid="stSidebar"] {
        background-color: #F3FAF6;
        border-right: 1px solid #D5ECE0;
    }
    .sahulat-header {
        background: linear-gradient(90deg, #0B6E4F 0%, #109B6E 100%);
        color: #FFFFFF;
        padding: 1.1rem 1.4rem;
        border-radius: 12px;
        margin-bottom: 1rem;
    }
    .sahulat-card {
        background-color: #FFFFFF;
        border: 1px solid #D5ECE0;
        border-left: 5px solid #0B6E4F;
        border-radius: 10px;
        padding: 0.9rem 1.1rem;
        margin-bottom: 0.75rem;
        box-shadow: 0 1px 4px rgba(11, 110, 79, 0.06);
    }
    .sahulat-badge {
        display: inline-block;
        background-color: #E6F6EE;
        color: #0B6E4F;
        font-weight: 600;
        font-size: 0.78rem;
        padding: 2px 8px;
        border-radius: 999px;
        border: 1px solid #B7E4CC;
    }
    .sahulat-warn {
        background-color: #FFFBEB;
        border: 1px solid #FDE68A;
        border-left: 5px solid #D97706;
        border-radius: 8px;
        padding: 0.75rem 1rem;
        margin-bottom: 0.85rem;
        color: #78350F;
    }
    div.stButton > button[kind="primary"] {
        background-color: #0B6E4F;
        border-color: #0B6E4F;
        color: #FFFFFF;
    }
    div.stButton > button[kind="primary"]:hover {
        background-color: #09593F;
        border-color: #09593F;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_resource
def _bootstrap_database() -> str:
    """Ensure SQLite database is initialized and seeded once."""
    path = init_db()
    return str(path)


def _get_session_id(customer_id: str) -> str:
    """Use a deterministic per-customer persistent session ID so chat & spend survive restarts."""
    return f"SESSION-{customer_id}"


def _get_provider_reviews(provider_id: str, limit: int = 2) -> list[dict]:
    """Fetch recent authentic customer reviews for a provider from SQLite reviews table."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT r.rating, r.comment, r.reviewed_at
            FROM reviews r
            JOIN bookings b ON r.booking_id = b.booking_id
            WHERE b.provider_id = ? AND COALESCE(r.comment, '') != ''
            ORDER BY r.reviewed_at DESC
            LIMIT ?
            """,
            (provider_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def _render_provider_card(p: dict) -> None:
    verified_badge = "Verified ID" if p["verified"] else "Standard"
    revs = _get_provider_reviews(p["provider_id"], limit=1)
    rev_html = ""
    if revs:
        rev_html = (
            f"<div style='margin-top:0.3rem; font-size:0.82rem; color:#0B6E4F;'>"
            f"<em>Recent Review ({revs[0]['rating']}/5): \"{revs[0]['comment']}\"</em></div>"
        )
    st.markdown(
        f"""
        <div class="sahulat-card">
            <div style="display:flex; justify-content:space-between; align-items:center;">
                <div>
                    <strong style="font-size:1.05rem; color:#0B6E4F;">{p['provider_name']}</strong>
                    <span style="color:#5B7065;">({p['provider_id']})</span>
                </div>
                <span class="sahulat-badge">{verified_badge} • ⭐ {p['rating_avg']}/5</span>
            </div>
            <div style="margin-top:0.35rem; font-size:0.9rem; color:#233D33;">
                <strong>Service:</strong> {p['service_name']} ({p['service_id']}) &nbsp;|&nbsp;
                <strong>Experience:</strong> {p['years_experience']} yrs &nbsp;|&nbsp;
                <strong>Price Range:</strong> PKR {p['min_price_pkr']:,.0f} – {p['max_price_pkr']:,.0f}
            </div>
            <div style="margin-top:0.25rem; font-size:0.84rem; color:#4B6358;">
                <strong>Karachi Areas:</strong> {p['areas_served'].replace(';', ', ')}
            </div>
            {rev_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def page_home_dashboard() -> None:
    st.markdown(
        '<div class="sahulat-header"><h2 style="margin:0;">Sahulat AI – Smart Service Concierge</h2>'
        '<p style="margin:0.25rem 0 0 0; opacity:0.92;">FemHack 2026 Multi-Agent Concierge • Karachi Operations Overview</p></div>',
        unsafe_allow_html=True,
    )

    with get_connection() as conn:
        kpi = conn.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM bookings) AS total_bookings,
                (SELECT COUNT(*) FROM providers) AS total_providers,
                (SELECT COUNT(*) FROM providers WHERE verified = 1) AS verified_providers,
                (SELECT ROUND(AVG(rating_avg), 2) FROM providers) AS avg_rating,
                (SELECT ROUND(COALESCE(SUM(amount_pkr), 0), 0) FROM payment_transactions WHERE status = 'Completed') AS total_volume_pkr
            """
        ).fetchone()
        bookings_df = pd.read_sql_query(
            """
            SELECT b.booking_id, s.category, s.service_name, b.area, b.status, b.quoted_price_pkr, b.channel
            FROM bookings b
            JOIN services s ON b.service_id = s.service_id
            """,
            conn,
        )
        payments_df = pd.read_sql_query(
            "SELECT method, amount_pkr, is_flagged_fraud FROM payment_transactions",
            conn,
        )

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Total Bookings", f"{kpi['total_bookings']:,}")
    c2.metric("Service Providers", f"{kpi['total_providers']}")
    verified_pct = (kpi["verified_providers"] / max(1, kpi["total_providers"])) * 100
    c3.metric("Verified Providers", f"{verified_pct:.0f}%")
    c4.metric("Avg Provider Rating", f"{kpi['avg_rating']} / 5")
    c5.metric("Payment Volume", f"PKR {kpi['total_volume_pkr']:,.0f}")

    providers_json_count = len(load_providers_json())
    st.caption(
        f"Data Pack Sync: `providers.json` ({providers_json_count} enriched records), "
        "`reviews.csv`, `bookings_lookup.xlsx`, `customer_requests.xlsx`, and `sahulat_policies_faq.md` active."
    )

    col_left, col_right = st.columns(2)
    with col_left:
        cat_counts = bookings_df["category"].value_counts().reset_index()
        cat_counts.columns = ["Category", "Bookings"]
        fig_cat = px.bar(
            cat_counts,
            x="Category",
            y="Bookings",
            title="Bookings by Service Category",
            color_discrete_sequence=["#0B6E4F"],
        )
        fig_cat.update_layout(plot_bgcolor="#FFFFFF", paper_bgcolor="#FFFFFF", height=340)
        st.plotly_chart(fig_cat, use_container_width=True)

    with col_right:
        area_counts = bookings_df["area"].value_counts().reset_index()
        area_counts.columns = ["Karachi Area", "Bookings"]
        fig_area = px.bar(
            area_counts,
            x="Karachi Area",
            y="Bookings",
            title="Bookings Across Karachi Areas",
            color_discrete_sequence=["#10B981"],
        )
        fig_area.update_layout(plot_bgcolor="#FFFFFF", paper_bgcolor="#FFFFFF", height=340)
        st.plotly_chart(fig_area, use_container_width=True)

    col_b1, col_b2 = st.columns(2)
    with col_b1:
        status_counts = bookings_df["status"].value_counts().reset_index()
        status_counts.columns = ["Status", "Count"]
        fig_status = px.pie(
            status_counts,
            names="Status",
            values="Count",
            title="Booking Status Distribution",
            color_discrete_sequence=["#0B6E4F", "#10B981", "#6EE7B7", "#F59E0B", "#EF4444"],
        )
        fig_status.update_layout(height=340)
        st.plotly_chart(fig_status, use_container_width=True)

    with col_b2:
        pay_counts = payments_df["method"].value_counts().reset_index()
        pay_counts.columns = ["Payment Method", "Transactions"]
        fig_pay = px.bar(
            pay_counts,
            x="Payment Method",
            y="Transactions",
            title="Payment Transactions by Method",
            color_discrete_sequence=["#047857"],
        )
        fig_pay.update_layout(plot_bgcolor="#FFFFFF", paper_bgcolor="#FFFFFF", height=340)
        st.plotly_chart(fig_pay, use_container_width=True)


def page_ai_chat(orchestrator: OrchestratorAgent, customer_id: str, session_id: str, session_data: dict) -> None:
    st.markdown(
        '<div class="sahulat-header"><h2 style="margin:0;">AI Concierge Chat (English & Roman Urdu)</h2>'
        f'<p style="margin:0.25rem 0 0 0; opacity:0.92;">Active Mode: {get_mode_label()} • Persistent Session: {session_id}</p></div>',
        unsafe_allow_html=True,
    )

    st.caption("Quick test messages (click to send):")
    quick_prompts = [
        "Mujhe Karachi mein plumber book karwana hai.",
        "Find an electrician in Gulshan-e-Iqbal.",
        "Doctor appointment chahiye.",
        "What is your refund policy?",
        "Meri booking cancel karni hai.",
        "Mera payment deduct ho gaya lekin booking confirm nahi hui.",
    ]
    q_cols = st.columns(3)
    triggered_prompt = None
    for idx, qp in enumerate(quick_prompts):
        if q_cols[idx % 3].button(qp, key=f"qp_{idx}", use_container_width=True):
            triggered_prompt = qp

    # Show active pending confirmation banner if an action is awaiting explicit approval
    pending_raw = session_data.get("pending_action_json") or "{}"
    try:
        pending_action = json.loads(pending_raw)
    except json.JSONDecodeError:
        pending_action = {}

    if pending_action and pending_action.get("type"):
        st.markdown(
            f'<div class="sahulat-warn"><strong>Pending Confirmation ({pending_action.get("type")}):</strong> '
            f'{json.dumps(pending_action)}</div>',
            unsafe_allow_html=True,
        )
        b_col1, b_col2, _ = st.columns([1, 1, 4])
        if b_col1.button("Confirm & Execute", type="primary", key="chat_confirm_btn"):
            orchestrator.handle_message(
                session_id=session_id,
                customer_id=customer_id,
                user_message="Yes, I confirm.",
                confirm_pending=True,
            )
            st.rerun()
        if b_col2.button("Cancel Action", key="chat_cancel_btn"):
            orchestrator.handle_message(
                session_id=session_id,
                customer_id=customer_id,
                user_message="No, cancel.",
                cancel_pending=True,
            )
            st.rerun()

    # Load full persisted chat history from SQLite
    history = get_conversation_messages(session_id=session_id, limit=60)
    if not history:
        with st.chat_message("assistant"):
            st.markdown(
                "Assalam-o-Alaikum! I am **Sahulat AI**. Ask me in English or Roman Urdu to find or book "
                "Karachi home services, schedule health appointments, check your bookings, or explain Sahulat policies."
            )
    else:
        for msg in history:
            role = "user" if msg["role"] == "user" else "assistant"
            with st.chat_message(role):
                if role == "assistant" and msg.get("agent_name"):
                    st.caption(f"Agent: `{msg['agent_name']}` • {msg['created_at']}")
                st.markdown(msg["content"])

    user_input = st.chat_input("Type your message in English or Roman Urdu...")
    final_prompt = triggered_prompt or user_input
    if final_prompt:
        orchestrator.handle_message(
            session_id=session_id,
            customer_id=customer_id,
            user_message=final_prompt,
        )
        st.rerun()


def page_service_booking(
    category: str,
    title: str,
    customer_id: str,
    session_id: str,
    default_area: str,
    health_disclaimer: bool = False,
) -> None:
    st.markdown(
        f'<div class="sahulat-header"><h2 style="margin:0;">{title}</h2>'
        f'<p style="margin:0.25rem 0 0 0; opacity:0.92;">Real providers, verified badges, PKR price ranges & live slots</p></div>',
        unsafe_allow_html=True,
    )

    if health_disclaimer:
        st.markdown(
            '<div class="sahulat-warn"><strong>Medical Safety Notice:</strong> Sahulat AI schedules non-emergency '
            'appointments only. It never provides medical diagnoses or emergency treatment advice. '
            'For emergencies, call Rescue 1122 / Edhi 115 immediately.</div>',
            unsafe_allow_html=True,
        )

    svc_res = get_service_details(category=category)
    services = svc_res["data"].get("services", [])
    service_names = ["All"] + [s["service_name"] for s in services]

    f1, f2, f3, f4 = st.columns([2, 2, 1.5, 1.5])
    selected_svc = f1.selectbox("Service Type", service_names, key=f"{category}_svc")
    area_options = ["All Areas"] + list(KARACHI_AREAS)
    default_idx = area_options.index(default_area) if default_area in area_options else 0
    selected_area = f2.selectbox("Karachi Area", area_options, index=default_idx, key=f"{category}_area")
    verified_only = f3.checkbox("Verified Only", value=False, key=f"{category}_ver")
    min_rating = f4.slider("Min Rating", 0.0, 5.0, 3.0, 0.2, key=f"{category}_rat")

    prov_res = search_providers(
        service_query=None if selected_svc == "All" else selected_svc,
        category=category,
        area=None if selected_area == "All Areas" else selected_area,
        verified_only=verified_only,
        min_rating=min_rating,
        limit=12,
    )
    providers = prov_res["data"].get("providers", [])

    if not providers:
        st.info("No providers match your current filter. Try relaxing the area or rating filter.")
        return

    st.subheader(f"Available Providers ({len(providers)})")
    for p in providers[:6]:
        _render_provider_card(p)

    st.divider()
    st.subheader("Create Booking (Explicit Confirmation Required)")
    prov_labels = {
        f"{p['provider_id']} – {p['provider_name']} ({p['service_name']}, PKR {p['min_price_pkr']:,.0f}-{p['max_price_pkr']:,.0f})": p
        for p in providers
    }
    chosen_label = st.selectbox("Select Provider", list(prov_labels.keys()), key=f"{category}_book_prov")
    chosen_prov = prov_labels[chosen_label]

    avail_res = check_availability(provider_id=chosen_prov["provider_id"], limit=30)
    slots = avail_res["data"].get("slots", [])
    if not slots:
        st.warning("This provider currently has no open slots in Dec 6–12, 2026.")
        return

    slot_labels = {f"{s['date']} at {s['slot']}": s for s in slots}
    chosen_slot_label = st.selectbox("Select Available Slot", list(slot_labels.keys()), key=f"{category}_slot")
    chosen_slot = slot_labels[chosen_slot_label]

    served_areas = [a.strip() for a in chosen_prov["areas_served"].split(";")]
    booking_area = st.selectbox(
        "Service Area",
        served_areas,
        index=served_areas.index(selected_area) if selected_area in served_areas else 0,
        key=f"{category}_b_area",
    )
    quoted_price = st.slider(
        "Estimated Quote (PKR within official range)",
        min_value=int(chosen_prov["min_price_pkr"]),
        max_value=int(chosen_prov["max_price_pkr"]),
        value=int((chosen_prov["min_price_pkr"] + chosen_prov["max_price_pkr"]) / 2),
        step=50,
        key=f"{category}_price",
    )
    notes = st.text_input("Notes / Instructions (optional)", key=f"{category}_notes")
    confirm_box = st.checkbox(
        f"I explicitly confirm booking {chosen_prov['service_name']} with {chosen_prov['provider_name']} "
        f"in {booking_area} on {chosen_slot['date']} at {chosen_slot['slot']} (PKR {quoted_price:,}).",
        key=f"{category}_confirm_chk",
    )

    if st.button("Confirm & Book Now", type="primary", key=f"{category}_book_btn"):
        res = create_booking(
            customer_id=customer_id,
            provider_id=chosen_prov["provider_id"],
            service_id=chosen_prov["service_id"],
            area=booking_area,
            scheduled_for=chosen_slot["date"],
            slot=chosen_slot["slot"],
            quoted_price_pkr=float(quoted_price),
            confirmed=confirm_box,
            session_id=session_id,
            channel="Web",
            notes=notes,
        )
        if res["success"]:
            st.success(res["message"])
        else:
            st.error(res["message"])


def page_my_bookings(customer_id: str) -> None:
    st.markdown(
        '<div class="sahulat-header"><h2 style="margin:0;">My Bookings & History</h2>'
        f'<p style="margin:0.25rem 0 0 0; opacity:0.92;">Scoped strictly to synthetic customer {customer_id}</p></div>',
        unsafe_allow_html=True,
    )

    status_filter = st.selectbox(
        "Filter by Status", ["All", "Pending", "In Progress", "Completed", "Cancelled", "No-show"]
    )
    hist = get_booking_history(
        customer_id=customer_id,
        status=None if status_filter == "All" else status_filter,
        limit=50,
    )
    bookings = hist["data"].get("bookings", [])
    audit = hist["data"].get("audit_history", [])

    if not bookings:
        st.info("No bookings found for this filter.")
    else:
        df = pd.DataFrame(bookings)[
            [
                "booking_id",
                "service_name",
                "category",
                "provider_name",
                "area",
                "scheduled_for",
                "slot",
                "status",
                "quoted_price_pkr",
                "paid_amount_pkr",
            ]
        ]
        st.dataframe(df, use_container_width=True, hide_index=True)

        active_bookings = [b for b in bookings if b["status"] in ("Pending", "In Progress", "Confirmed")]
        if active_bookings:
            c1, c2 = st.columns(2)
            with c1:
                st.subheader("Cancel a Booking")
                cancel_bid = st.selectbox(
                    "Booking to Cancel",
                    [b["booking_id"] for b in active_bookings],
                    key="cancel_bid_sel",
                )
                cancel_reason = st.text_input("Reason (optional)", key="cancel_reason")
                hours_before = st.number_input(
                    "Hours before scheduled slot", min_value=0.0, max_value=72.0, value=6.0, step=0.5
                )
                confirm_cancel = st.checkbox(
                    f"I explicitly confirm cancelling booking {cancel_bid}.", key="confirm_cancel_chk"
                )
                if st.button("Cancel Booking", type="primary", key="cancel_exec_btn"):
                    res = cancel_booking(
                        booking_id=cancel_bid,
                        customer_id=customer_id,
                        reason=cancel_reason,
                        confirmed=confirm_cancel,
                        hours_before_slot=hours_before,
                    )
                    if res["success"]:
                        st.success(res["message"])
                        st.rerun()
                    else:
                        st.error(res["message"])

            with c2:
                st.subheader("Reschedule a Booking")
                resch_bid = st.selectbox(
                    "Booking to Reschedule",
                    [b["booking_id"] for b in active_bookings],
                    key="resch_bid_sel",
                )
                chosen_b = next(b for b in active_bookings if b["booking_id"] == resch_bid)
                avail = check_availability(provider_id=chosen_b["provider_id"], limit=20)
                open_slots = avail["data"].get("slots", [])
                if not open_slots:
                    st.info("No open slots available for this provider.")
                else:
                    slot_opts = {f"{s['date']} {s['slot']}": s for s in open_slots}
                    picked = st.selectbox("New Slot", list(slot_opts.keys()), key="resch_slot_sel")
                    picked_slot = slot_opts[picked]
                    confirm_resch = st.checkbox(
                        f"I confirm rescheduling {resch_bid} to {picked}.", key="confirm_resch_chk"
                    )
                    if st.button("Reschedule Booking", type="primary", key="resch_exec_btn"):
                        res = reschedule_booking(
                            booking_id=resch_bid,
                            customer_id=customer_id,
                            new_date=picked_slot["date"],
                            new_slot=picked_slot["slot"],
                            confirmed=confirm_resch,
                        )
                        if res["success"]:
                            st.success(res["message"])
                            st.rerun()
                        else:
                            st.error(res["message"])

    if audit:
        st.subheader("Booking Audit Trail")
        st.dataframe(pd.DataFrame(audit), use_container_width=True, hide_index=True)

    with st.expander("Order & Refund Eligibility Lookup (bookings_lookup.xlsx)"):
        lookup_df = load_bookings_lookup_df()
        search_bid = st.text_input("Filter Lookup by Booking ID", placeholder="e.g. B000620", key="lookup_bid")
        if search_bid:
            filtered = lookup_df[lookup_df["booking_id"].astype(str).str.contains(search_bid.strip(), case=False)]
            st.dataframe(filtered, use_container_width=True, hide_index=True)
        else:
            st.dataframe(lookup_df.head(20), use_container_width=True, hide_index=True)


def page_payments(customer_id: str, session_id: str, session_data: dict) -> None:
    st.markdown(
        '<div class="sahulat-header"><h2 style="margin:0;">Payments Sandbox (Simulated Only)</h2>'
        '<p style="margin:0.25rem 0 0 0; opacity:0.92;">Enforces explicit confirmation and per-session spending limit • No real banking</p></div>',
        unsafe_allow_html=True,
    )

    limit_pkr = float(session_data.get("spending_limit_pkr", 10000))
    spent_pkr = float(session_data.get("total_spent_pkr", 0))
    remaining_pkr = max(0.0, limit_pkr - spent_pkr)

    m1, m2, m3 = st.columns(3)
    m1.metric("Session Spending Limit", f"PKR {limit_pkr:,.0f}")
    m2.metric("Session Spent So Far", f"PKR {spent_pkr:,.0f}")
    m3.metric("Remaining Session Budget", f"PKR {remaining_pkr:,.0f}")

    hist = get_booking_history(customer_id=customer_id, limit=25)
    payable = [b for b in hist["data"].get("bookings", []) if b["status"] != "Cancelled"]

    st.subheader("Simulate Payment for a Booking")
    if not payable:
        st.info("You have no active bookings to pay for. Book a service first!")
    else:
        booking_map = {
            f"{b['booking_id']} – {b['service_name']} (Quoted: PKR {b['quoted_price_pkr']:,.0f}, Status: {b['status']})": b
            for b in payable
        }
        chosen_lbl = st.selectbox("Select Booking", list(booking_map.keys()))
        chosen_b = booking_map[chosen_lbl]
        method = st.selectbox("Payment Method", list(ACCEPTED_PAYMENT_METHODS), index=4)
        amount = st.number_input(
            "Amount (PKR)",
            min_value=50.0,
            max_value=100000.0,
            value=float(chosen_b["quoted_price_pkr"]),
            step=100.0,
        )
        confirm_pay = st.checkbox(
            f"I explicitly confirm simulating a {method} payment of PKR {amount:,.0f} for {chosen_b['booking_id']}."
        )
        if st.button("Simulate Payment", type="primary"):
            res = simulate_wallet_charge(
                customer_id=customer_id,
                booking_id=chosen_b["booking_id"],
                amount_pkr=amount,
                method=method,
                confirmed=confirm_pay,
                session_id=session_id,
                spending_limit_pkr=limit_pkr,
            )
            if res["success"]:
                st.success(res["message"])
                st.rerun()
            else:
                st.error(res["message"])

    st.subheader("Your Payment Transactions")
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT payment_id, booking_id, method, amount_pkr, status, paid_at, simulated, notes
            FROM payment_transactions
            WHERE customer_id = ?
            ORDER BY paid_at DESC
            """,
            (customer_id,),
        ).fetchall()
    if rows:
        st.dataframe(pd.DataFrame([dict(r) for r in rows]), use_container_width=True, hide_index=True)
    else:
        st.info("No payment transactions recorded yet for this customer.")


def page_help_and_policies(customer_id: str) -> None:
    st.markdown(
        '<div class="sahulat-header"><h2 style="margin:0;">Help, Official Policies & Support</h2>'
        '<p style="margin:0.25rem 0 0 0; opacity:0.92;">Authoritative FAQ from sahulat_policies_faq.md & Support Ticket Escalation</p></div>',
        unsafe_allow_html=True,
    )

    col_faq, col_tkt = st.columns([1.2, 1])
    with col_faq:
        st.subheader("Search Official Policies")
        q = st.text_input("Ask a policy question (English or Roman Urdu)", placeholder="e.g., What is your refund policy?")
        if q:
            res = retrieve_policy(q)
            for sec in res["data"].get("sections", []):
                st.markdown(f"**{sec['section']}**")
                for b in sec["bullets"]:
                    st.markdown(f"- {b}")
        else:
            for sec in load_policy_sections():
                with st.expander(sec["section"], expanded=True):
                    for b in sec["bullets"]:
                        st.markdown(f"- {b}")

    with col_tkt:
        st.subheader("Create Support Ticket")
        subject = st.text_input("Subject", placeholder="e.g., Payment deducted / Overcharged / Safety complaint")
        category = st.selectbox("Category", ["Payments", "Refunds", "Overcharge", "Safety", "General"])
        booking_id = st.text_input("Booking ID (optional)", placeholder="e.g., B008074")
        description = st.text_area("Describe your issue")
        urgent = st.checkbox("Urgent Safety Issue (escalate immediately to human support)")
        if st.button("Submit Support Ticket", type="primary"):
            res = create_support_ticket(
                customer_id=customer_id,
                subject=subject,
                description=description,
                category=category,
                booking_id=booking_id or None,
                urgent_safety=urgent,
            )
            if res["success"]:
                st.success(res["message"])
            else:
                st.error(res["message"])

        with get_connection() as conn:
            tickets = conn.execute(
                """
                SELECT ticket_id, category, priority, subject, status, escalated_to_human, created_at
                FROM support_tickets WHERE customer_id = ? ORDER BY created_at DESC
                """,
                (customer_id,),
            ).fetchall()
        if tickets:
            st.subheader("Your Support Tickets")
            st.dataframe(pd.DataFrame([dict(t) for t in tickets]), use_container_width=True, hide_index=True)

    with st.expander("Official Data Pack: Sample Customer Support Requests (customer_requests.xlsx)"):
        st.dataframe(load_customer_requests_df(), use_container_width=True, hide_index=True)


def page_agent_monitoring() -> None:
    st.markdown(
        '<div class="sahulat-header"><h2 style="margin:0;">Agent Monitoring, Traces & Evaluation</h2>'
        '<p style="margin:0.25rem 0 0 0; opacity:0.92;">PII-redacted agent execution traces and 10-scenario automated evaluation</p></div>',
        unsafe_allow_html=True,
    )

    traces = get_agent_traces(limit=150)
    t_col1, t_col2, t_col3 = st.columns(3)
    t_col1.metric("Recorded Traces", len(traces))
    avg_ms = sum(t["duration_ms"] for t in traces) / len(traces) if traces else 0.0
    t_col2.metric("Avg Latency", f"{avg_ms:.1f} ms")
    blocked_cnt = sum(1 for t in traces if t["tool_status"] == "blocked")
    t_col3.metric("Guardrail Blocks", blocked_cnt)

    if traces:
        df = pd.DataFrame(traces)
        c1, c2 = st.columns(2)
        with c1:
            agent_counts = df["selected_agent"].value_counts().reset_index()
            agent_counts.columns = ["Agent", "Executions"]
            st.plotly_chart(
                px.bar(
                    agent_counts,
                    x="Agent",
                    y="Executions",
                    title="Agent Routing Distribution",
                    color_discrete_sequence=["#0B6E4F"],
                ),
                use_container_width=True,
            )
        with c2:
            intent_counts = df["detected_intent"].value_counts().reset_index()
            intent_counts.columns = ["Intent", "Count"]
            st.plotly_chart(
                px.pie(intent_counts, names="Intent", values="Count", title="Detected Intents"),
                use_container_width=True,
            )

        st.subheader("Recent Redacted Agent Traces")
        show_cols = [
            "trace_id",
            "customer_id_hash",
            "redacted_request",
            "detected_intent",
            "selected_agent",
            "handoff_to",
            "tool_name",
            "tool_status",
            "duration_ms",
            "created_at",
        ]
        st.dataframe(df[show_cols], use_container_width=True, hide_index=True)

        with st.expander("Inspect Detailed Trace & Redacted Log File"):
            sel_tid = st.selectbox("Select Trace ID", df["trace_id"].tolist(), key="trace_inspect_sel")
            sel_row = df[df["trace_id"] == sel_tid].iloc[0].to_dict()
            st.json(sel_row)
            log_file = Path("logs/sahulat.log")
            if log_file.exists():
                lines = log_file.read_text(encoding="utf-8").splitlines()[-15:]
                st.code("\n".join(lines), language="text")
    else:
        st.info("No agent traces logged yet. Send a message in AI Concierge Chat to generate traces.")

    st.divider()
    st.subheader("10-Scenario Automated Evaluation Suite")
    if st.button("Run 10-Scenario Evaluation Now", type="primary"):
        from evaluation.run_evaluation import run_all_scenarios

        summary = run_all_scenarios()
        st.metric("Evaluation Pass Rate", f"{summary['passed']}/{summary['total']} ({summary['pass_rate_pct']:.1f}%)")
        st.dataframe(pd.DataFrame(summary["results"]), use_container_width=True, hide_index=True)


def main() -> None:
    _bootstrap_database()
    orchestrator = OrchestratorAgent()

    with st.sidebar:
        st.markdown("### Sahulat AI")
        st.caption(get_mode_label())

        customers = get_synthetic_customers(limit=25)
        cust_map = {
            f"{c['customer_id']} – {c['full_name']} ({c['area']})": c for c in customers
        }
        selected_cust_label = st.selectbox(
            "Demo Customer Profile (Synthetic)", list(cust_map.keys()), key="sidebar_customer"
        )
        active_cust = cust_map[selected_cust_label]
        customer_id = active_cust["customer_id"]
        session_id = _get_session_id(customer_id)
        session_data = get_or_create_session(session_id=session_id, customer_id=customer_id)

        # Persistent session preferences
        area_idx = (
            KARACHI_AREAS.index(session_data["selected_area"])
            if session_data.get("selected_area") in KARACHI_AREAS
            else 0
        )
        chosen_area = st.selectbox("Session Karachi Area", list(KARACHI_AREAS), index=area_idx)
        new_limit = st.number_input(
            "Session Spending Limit (PKR)",
            min_value=500,
            max_value=100000,
            value=int(session_data.get("spending_limit_pkr", 10000)),
            step=500,
        )
        if chosen_area != session_data.get("selected_area") or float(new_limit) != float(
            session_data.get("spending_limit_pkr", 10000)
        ):
            session_data = update_session_state(
                session_id=session_id,
                selected_area=chosen_area,
                spending_limit_pkr=float(new_limit),
            )

        st.markdown("---")
        page = st.radio(
            "Navigation",
            [
                "Home Dashboard",
                "AI Concierge Chat",
                "Home Services",
                "Health Appointments",
                "My Bookings",
                "Payments",
                "Help & Policies",
                "Agent Monitoring",
            ],
        )
        st.markdown("---")
        st.caption(
            f"Customer: `{customer_id}`\n\n"
            f"Preferred Lang: `{active_cust['preferred_language']}`\n\n"
            f"Session Spend: `PKR {float(session_data.get('total_spent_pkr', 0)):,.0f} / {float(session_data.get('spending_limit_pkr', 10000)):,.0f}`"
        )

    if page == "Home Dashboard":
        page_home_dashboard()
    elif page == "AI Concierge Chat":
        page_ai_chat(orchestrator, customer_id, session_id, session_data)
    elif page == "Home Services":
        page_service_booking(
            category="Home Services",
            title="Home Services (Karachi)",
            customer_id=customer_id,
            session_id=session_id,
            default_area=session_data.get("selected_area") or active_cust["area"],
            health_disclaimer=False,
        )
    elif page == "Health Appointments":
        page_service_booking(
            category="Health",
            title="Health Appointments (Karachi)",
            customer_id=customer_id,
            session_id=session_id,
            default_area=session_data.get("selected_area") or active_cust["area"],
            health_disclaimer=True,
        )
    elif page == "My Bookings":
        page_my_bookings(customer_id)
    elif page == "Payments":
        page_payments(customer_id, session_id, session_data)
    elif page == "Help & Policies":
        page_help_and_policies(customer_id)
    elif page == "Agent Monitoring":
        page_agent_monitoring()


if __name__ == "__main__":
    main()
