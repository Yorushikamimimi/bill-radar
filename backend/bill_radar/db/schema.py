"""SQLite schema initialization for bill-radar."""

from __future__ import annotations

import sqlite3

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS import_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_name TEXT NOT NULL,
    file_sha256 TEXT NOT NULL UNIQUE,
    channel TEXT NOT NULL,
    row_count INTEGER NOT NULL,
    inserted_count INTEGER NOT NULL,
    skipped_dup_count INTEGER NOT NULL,
    imported_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS raw_transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL REFERENCES import_batches(id) ON DELETE CASCADE,
    fingerprint TEXT NOT NULL UNIQUE,
    channel TEXT NOT NULL,
    account_label TEXT NOT NULL,
    external_tx_id TEXT NOT NULL,
    tx_time TEXT NOT NULL,
    post_time TEXT NOT NULL,
    direction TEXT NOT NULL,
    orig_currency TEXT NOT NULL,
    orig_amount_cents INTEGER NOT NULL,
    cny_amount_cents INTEGER NOT NULL,
    fx_rate_used TEXT NOT NULL,
    fx_source TEXT NOT NULL,
    raw_merchant TEXT NOT NULL,
    norm_merchant TEXT NOT NULL,
    tx_type TEXT NOT NULL,
    payment_method TEXT NOT NULL,
    raw_status TEXT NOT NULL,
    raw_remark TEXT NOT NULL,
    raw_payload_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_raw_tx_time ON raw_transactions(tx_time);
CREATE INDEX IF NOT EXISTS idx_raw_norm_merchant ON raw_transactions(norm_merchant);
CREATE INDEX IF NOT EXISTS idx_raw_channel ON raw_transactions(channel);

CREATE TABLE IF NOT EXISTS reconcile_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    link_key TEXT NOT NULL UNIQUE,
    link_type TEXT NOT NULL,
    primary_tx_id INTEGER NOT NULL REFERENCES raw_transactions(id) ON DELETE CASCADE,
    secondary_tx_id INTEGER NOT NULL REFERENCES raw_transactions(id) ON DELETE CASCADE,
    offset_cny_cents INTEGER NOT NULL,
    confidence TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    reason_text TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tx_effective_state (
    tx_id INTEGER PRIMARY KEY REFERENCES raw_transactions(id) ON DELETE CASCADE,
    accounting_role TEXT NOT NULL,
    effective_cny_cents INTEGER NOT NULL,
    category TEXT NOT NULL,
    category_source TEXT NOT NULL DEFAULT 'rule',
    user_flag TEXT NOT NULL DEFAULT '',
    is_pending_review INTEGER NOT NULL DEFAULT 0,
    effective_fx_rate TEXT NOT NULL,
    effective_fx_source TEXT NOT NULL,
    effective_cny_base_cents INTEGER NOT NULL,
    rule_trace_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS review_overrides (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_type TEXT NOT NULL,
    target_key TEXT NOT NULL UNIQUE,
    decision TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS subscription_candidates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sub_key TEXT NOT NULL UNIQUE,
    norm_merchant TEXT NOT NULL,
    display_name TEXT NOT NULL,
    billing_cycle TEXT NOT NULL,
    avg_orig_cents INTEGER NOT NULL,
    orig_currency TEXT NOT NULL,
    est_monthly_cny_cents INTEGER NOT NULL,
    est_annual_cny_cents INTEGER NOT NULL,
    charge_count INTEGER NOT NULL,
    last_charge_date TEXT NOT NULL,
    next_expected_date TEXT NOT NULL,
    detection_source TEXT NOT NULL,
    price_hike_pct REAL NOT NULL DEFAULT 0.0,
    status TEXT NOT NULL DEFAULT 'active',
    recharged_after_cancel INTEGER NOT NULL DEFAULT 0,
    channel_summary TEXT NOT NULL DEFAULT '',
    unsubscribe_hint TEXT NOT NULL DEFAULT '',
    evidence_tx_ids_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS csv_mapping_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    headers_signature TEXT NOT NULL,
    mapping_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS merchant_category_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    norm_merchant TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS category_budgets (
    category TEXT PRIMARY KEY,
    monthly_limit_cents INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS custom_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS keyword_category_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    keyword TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_category_suggestions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    merchant_key TEXT NOT NULL UNIQUE,
    sample_merchant TEXT NOT NULL,
    sample_product TEXT NOT NULL DEFAULT '',
    suggested_category TEXT NOT NULL,
    model TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def init_db(conn: sqlite3.Connection) -> None:
    """Create all tables, indexes, and additive column migrations idempotently."""
    conn.executescript(SCHEMA_SQL)
    cols = {
        row[1]
        for row in conn.execute("PRAGMA table_info(tx_effective_state)").fetchall()
    }
    if "category_source" not in cols:
        conn.execute(
            "ALTER TABLE tx_effective_state ADD COLUMN category_source TEXT NOT NULL DEFAULT 'rule'"
        )
    if "user_flag" not in cols:
        conn.execute(
            "ALTER TABLE tx_effective_state ADD COLUMN user_flag TEXT NOT NULL DEFAULT ''"
        )
    conn.commit()
