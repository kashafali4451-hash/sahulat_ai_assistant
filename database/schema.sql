-- Sahulat AI SQLite Database Schema
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS customers (
    customer_id TEXT PRIMARY KEY,
    full_name TEXT NOT NULL,
    gender TEXT,
    email TEXT,
    phone TEXT,
    area TEXT NOT NULL,
    city TEXT NOT NULL DEFAULT 'Karachi',
    signup_date TEXT,
    preferred_language TEXT DEFAULT 'English'
);

CREATE TABLE IF NOT EXISTS services (
    service_id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    service_name TEXT NOT NULL,
    min_price_pkr REAL NOT NULL,
    max_price_pkr REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS providers (
    provider_id TEXT PRIMARY KEY,
    provider_name TEXT NOT NULL,
    service_id TEXT NOT NULL,
    category TEXT NOT NULL,
    areas_served TEXT NOT NULL,
    rating_avg REAL DEFAULT 0.0,
    years_experience INTEGER DEFAULT 0,
    verified INTEGER DEFAULT 0,
    joined_date TEXT,
    FOREIGN KEY (service_id) REFERENCES services(service_id)
);

CREATE TABLE IF NOT EXISTS provider_availability (
    availability_id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id TEXT NOT NULL,
    date TEXT NOT NULL,
    slot TEXT NOT NULL,
    is_booked INTEGER NOT NULL DEFAULT 0,
    UNIQUE(provider_id, date, slot),
    FOREIGN KEY (provider_id) REFERENCES providers(provider_id)
);

CREATE TABLE IF NOT EXISTS bookings (
    booking_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    provider_id TEXT NOT NULL,
    service_id TEXT NOT NULL,
    area TEXT NOT NULL,
    booked_at TEXT NOT NULL,
    scheduled_for TEXT NOT NULL,
    slot TEXT DEFAULT '',
    status TEXT NOT NULL,
    quoted_price_pkr REAL NOT NULL,
    channel TEXT NOT NULL DEFAULT 'AI Assistant',
    notes TEXT DEFAULT '',
    updated_at TEXT,
    FOREIGN KEY (customer_id) REFERENCES customers(customer_id),
    FOREIGN KEY (provider_id) REFERENCES providers(provider_id),
    FOREIGN KEY (service_id) REFERENCES services(service_id)
);

CREATE TABLE IF NOT EXISTS reviews (
    review_id TEXT PRIMARY KEY,
    booking_id TEXT NOT NULL,
    rating INTEGER NOT NULL,
    comment TEXT,
    reviewed_at TEXT,
    FOREIGN KEY (booking_id) REFERENCES bookings(booking_id)
);

CREATE TABLE IF NOT EXISTS conversation_sessions (
    session_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    selected_area TEXT,
    preferred_language TEXT DEFAULT 'English',
    spending_limit_pkr REAL NOT NULL DEFAULT 10000.0,
    total_spent_pkr REAL NOT NULL DEFAULT 0.0,
    active_agent TEXT DEFAULT 'OrchestratorAgent',
    pending_action_json TEXT DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
);

CREATE TABLE IF NOT EXISTS conversation_messages (
    message_id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    agent_name TEXT DEFAULT '',
    content TEXT NOT NULL,
    metadata_json TEXT DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES conversation_sessions(session_id)
);

CREATE TABLE IF NOT EXISTS booking_history (
    history_id INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_id TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    action TEXT NOT NULL,
    old_status TEXT,
    new_status TEXT NOT NULL,
    details TEXT DEFAULT '',
    performed_by TEXT DEFAULT 'AI Assistant',
    created_at TEXT NOT NULL,
    FOREIGN KEY (booking_id) REFERENCES bookings(booking_id),
    FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
);

CREATE TABLE IF NOT EXISTS payment_transactions (
    payment_id TEXT PRIMARY KEY,
    booking_id TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    session_id TEXT,
    method TEXT NOT NULL,
    amount_pkr REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'Completed',
    paid_at TEXT NOT NULL,
    is_flagged_fraud INTEGER NOT NULL DEFAULT 0,
    confirmed_by_user INTEGER NOT NULL DEFAULT 1,
    simulated INTEGER NOT NULL DEFAULT 1,
    notes TEXT DEFAULT '',
    FOREIGN KEY (booking_id) REFERENCES bookings(booking_id),
    FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
);

CREATE TABLE IF NOT EXISTS support_tickets (
    ticket_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    booking_id TEXT,
    category TEXT NOT NULL,
    priority TEXT NOT NULL DEFAULT 'NORMAL',
    subject TEXT NOT NULL,
    description TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Open',
    escalated_to_human INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
);

CREATE TABLE IF NOT EXISTS agent_traces (
    trace_id TEXT PRIMARY KEY,
    session_id TEXT,
    customer_id_hash TEXT NOT NULL,
    redacted_request TEXT NOT NULL,
    detected_intent TEXT NOT NULL,
    selected_agent TEXT NOT NULL,
    handoff_from TEXT DEFAULT '',
    handoff_to TEXT DEFAULT '',
    tool_name TEXT DEFAULT '',
    tool_args_redacted TEXT DEFAULT '{}',
    tool_status TEXT DEFAULT '',
    error_message TEXT DEFAULT '',
    duration_ms REAL DEFAULT 0.0,
    final_response TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_bookings_customer ON bookings(customer_id);
CREATE INDEX IF NOT EXISTS idx_bookings_provider_date ON bookings(provider_id, scheduled_for);
CREATE INDEX IF NOT EXISTS idx_availability_provider_date ON provider_availability(provider_id, date, is_booked);
CREATE INDEX IF NOT EXISTS idx_messages_session ON conversation_messages(session_id);
CREATE INDEX IF NOT EXISTS idx_payments_booking ON payment_transactions(booking_id);
CREATE INDEX IF NOT EXISTS idx_payments_customer ON payment_transactions(customer_id);
CREATE INDEX IF NOT EXISTS idx_traces_session ON agent_traces(session_id);
CREATE INDEX IF NOT EXISTS idx_tickets_customer ON support_tickets(customer_id);
