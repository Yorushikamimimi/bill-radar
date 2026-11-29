"""SQLite repository layer for idempotent ledger storage and queries."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from bill_radar.db.schema import init_db
from bill_radar.parsers.base import ParsedTransaction


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class LedgerRepository:
    """Manages local SQLite connection, idempotent imports, overrides, and queries."""

    def __init__(self, db_path: Path | str, *, readonly: bool = False) -> None:
        self.db_path = Path(db_path)
        self.readonly = readonly
        if readonly:
            if not self.db_path.exists():
                raise FileNotFoundError(f"账本数据库不存在：{self.db_path}")
            ro_uri = f"{self.db_path.resolve().as_uri()}?mode=ro"
            conn = sqlite3.connect(ro_uri, uri=True, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            try:
                conn.execute("PRAGMA query_only = ON;")
                conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
            except sqlite3.OperationalError:
                conn.close()
                conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA query_only = ON;")
            self.conn = conn
            return

        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON;")
        self.conn.execute("PRAGMA journal_mode = WAL;")
        init_db(self.conn)

    def close(self) -> None:
        self.conn.close()

    def reset_ledger(self) -> None:
        """Clear all imported bills, links, states, overrides, and subscriptions."""
        with self.conn:
            for table in (
                "subscription_candidates",
                "tx_effective_state",
                "reconcile_links",
                "review_overrides",
                "raw_transactions",
                "import_batches",
            ):
                self.conn.execute(f"DELETE FROM {table}")

    def batch_exists(self, file_sha256: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM import_batches WHERE file_sha256 = ?",
            (file_sha256,),
        ).fetchone()

    def insert_batch_and_transactions(
        self,
        *,
        file_name: str,
        file_sha256: str,
        channel: str,
        transactions: list[ParsedTransaction],
    ) -> dict[str, Any]:
        """Insert a new import batch and deduplicate rows by fingerprint."""
        existing_batch = self.batch_exists(file_sha256)
        if existing_batch is not None:
            return {
                "file_name": file_name,
                "channel": channel,
                "status": "duplicate_file_skipped",
                "row_count": existing_batch["row_count"],
                "inserted_count": 0,
                "skipped_dup_count": existing_batch["row_count"],
                "batch_id": existing_batch["id"],
            }

        now_iso = _utc_now_iso()
        inserted = 0
        skipped = 0

        with self.conn:
            cur = self.conn.execute(
                """
                INSERT INTO import_batches (
                    file_name, file_sha256, channel, row_count,
                    inserted_count, skipped_dup_count, imported_at
                ) VALUES (?, ?, ?, ?, 0, 0, ?)
                """,
                (file_name, file_sha256, channel, len(transactions), now_iso),
            )
            batch_id = int(cur.lastrowid)

            for tx in transactions:
                exists = self.conn.execute(
                    "SELECT 1 FROM raw_transactions WHERE fingerprint = ?",
                    (tx.fingerprint,),
                ).fetchone()
                if exists is not None:
                    skipped += 1
                    continue

                self.conn.execute(
                    """
                    INSERT INTO raw_transactions (
                        batch_id, fingerprint, channel, account_label, external_tx_id,
                        tx_time, post_time, direction, orig_currency, orig_amount_cents,
                        cny_amount_cents, fx_rate_used, fx_source, raw_merchant, norm_merchant,
                        tx_type, payment_method, raw_status, raw_remark, raw_payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        batch_id,
                        tx.fingerprint,
                        tx.channel,
                        tx.account_label,
                        tx.external_tx_id,
                        tx.tx_time,
                        tx.post_time,
                        tx.direction,
                        tx.orig_currency,
                        tx.orig_amount_cents,
                        tx.cny_amount_cents,
                        tx.fx_rate_used,
                        tx.fx_source,
                        tx.raw_merchant,
                        tx.norm_merchant,
                        tx.tx_type,
                        tx.payment_method,
                        tx.raw_status,
                        tx.raw_remark,
                        json.dumps(tx.raw_payload, ensure_ascii=False),
                    ),
                )
                inserted += 1

            self.conn.execute(
                """
                UPDATE import_batches
                SET inserted_count = ?, skipped_dup_count = ?
                WHERE id = ?
                """,
                (inserted, skipped, batch_id),
            )

        return {
            "file_name": file_name,
            "channel": channel,
            "status": "imported",
            "row_count": len(transactions),
            "inserted_count": inserted,
            "skipped_dup_count": skipped,
            "batch_id": batch_id,
        }

    def list_raw_transactions(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM raw_transactions ORDER BY tx_time ASC, id ASC"
        ).fetchall()
        return [dict(r) for r in rows]

    def count_raw_transactions(self) -> int:
        row = self.conn.execute("SELECT COUNT(*) AS cnt FROM raw_transactions").fetchone()
        return int(row["cnt"]) if row else 0

    def get_raw_transaction(self, tx_id: int) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM raw_transactions WHERE id = ?", (tx_id,)
        ).fetchone()
        return dict(row) if row is not None else None

    def list_import_batches(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM import_batches ORDER BY id DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_all_overrides(self) -> dict[str, dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM review_overrides").fetchall()
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            item = dict(r)
            item["payload"] = json.loads(item["payload_json"] or "{}")
            out[item["target_key"]] = item
        return out

    def upsert_override(
        self,
        *,
        target_type: str,
        target_key: str,
        decision: str,
        payload: dict[str, Any] | None = None,
    ) -> None:
        now_iso = _utc_now_iso()
        payload_str = json.dumps(payload or {}, ensure_ascii=False)
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO review_overrides (target_type, target_key, decision, payload_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(target_key) DO UPDATE SET
                    target_type = excluded.target_type,
                    decision = excluded.decision,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (target_type, target_key, decision, payload_str, now_iso),
            )

    def delete_override(self, target_key: str) -> bool:
        with self.conn:
            cur = self.conn.execute(
                "DELETE FROM review_overrides WHERE target_key = ?", (target_key,)
            )
            return cur.rowcount > 0

    def get_setting_bool(self, key: str, default: bool = False) -> bool:
        row = self.conn.execute(
            "SELECT decision FROM review_overrides WHERE target_type = 'setting' AND target_key = ?",
            (key,),
        ).fetchone()
        if row is None:
            return default
        return row["decision"] == "on"

    def get_manual_fx_rates(self) -> dict[str, str]:
        rows = self.conn.execute(
            "SELECT target_key, payload_json FROM review_overrides WHERE target_type = 'fx'"
        ).fetchall()
        rates: dict[str, str] = {}
        for r in rows:
            payload = json.loads(r["payload_json"] or "{}")
            if "rate" in payload:
                rates[r["target_key"]] = str(payload["rate"])
        return rates

    def replace_reconcile_results(
        self,
        *,
        links: list[dict[str, Any]],
        states: list[dict[str, Any]],
    ) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM reconcile_links")
            self.conn.execute("DELETE FROM tx_effective_state")

            for lnk in links:
                self.conn.execute(
                    """
                    INSERT INTO reconcile_links (
                        link_key, link_type, primary_tx_id, secondary_tx_id,
                        offset_cny_cents, confidence, rule_id, reason_text
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        lnk["link_key"],
                        lnk["link_type"],
                        lnk["primary_tx_id"],
                        lnk["secondary_tx_id"],
                        lnk["offset_cny_cents"],
                        lnk["confidence"],
                        lnk["rule_id"],
                        lnk["reason_text"],
                    ),
                )

            for st in states:
                self.conn.execute(
                    """
                    INSERT INTO tx_effective_state (
                        tx_id, accounting_role, effective_cny_cents, category,
                        category_source, user_flag,
                        is_pending_review, effective_fx_rate, effective_fx_source,
                        effective_cny_base_cents, rule_trace_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        st["tx_id"],
                        st["accounting_role"],
                        st["effective_cny_cents"],
                        st["category"],
                        st.get("category_source", "rule"),
                        st.get("user_flag", ""),
                        1 if st["is_pending_review"] else 0,
                        st["effective_fx_rate"],
                        st["effective_fx_source"],
                        st["effective_cny_base_cents"],
                        json.dumps(st["rule_trace"], ensure_ascii=False),
                    ),
                )

    def replace_subscriptions(self, candidates: list[dict[str, Any]]) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM subscription_candidates")
            for sub in candidates:
                self.conn.execute(
                    """
                    INSERT INTO subscription_candidates (
                        sub_key, norm_merchant, display_name, billing_cycle,
                        avg_orig_cents, orig_currency, est_monthly_cny_cents,
                        est_annual_cny_cents, charge_count, last_charge_date,
                        next_expected_date, detection_source, price_hike_pct,
                        status, recharged_after_cancel, channel_summary,
                        unsubscribe_hint, evidence_tx_ids_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        sub["sub_key"],
                        sub["norm_merchant"],
                        sub["display_name"],
                        sub["billing_cycle"],
                        sub["avg_orig_cents"],
                        sub["orig_currency"],
                        sub["est_monthly_cny_cents"],
                        sub["est_annual_cny_cents"],
                        sub["charge_count"],
                        sub["last_charge_date"],
                        sub["next_expected_date"],
                        sub["detection_source"],
                        sub["price_hike_pct"],
                        sub["status"],
                        1 if sub["recharged_after_cancel"] else 0,
                        sub["channel_summary"],
                        sub["unsubscribe_hint"],
                        json.dumps(sub["evidence_tx_ids"]),
                    ),
                )

    def list_joined_transactions(self, month: str | None = None) -> list[dict[str, Any]]:
        sql = """
            SELECT r.*, s.accounting_role, s.effective_cny_cents, s.category,
                   s.category_source, s.user_flag,
                   s.is_pending_review, s.effective_fx_rate, s.effective_fx_source,
                   s.effective_cny_base_cents, s.rule_trace_json
            FROM raw_transactions r
            LEFT JOIN tx_effective_state s ON r.id = s.tx_id
        """
        params: tuple[Any, ...] = ()
        if month and month != "all":
            sql += " WHERE substr(r.tx_time, 1, 7) = ?"
            params = (month,)
        sql += " ORDER BY r.tx_time DESC, r.id DESC"
        rows = self.conn.execute(sql, params).fetchall()
        result: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["rule_trace"] = json.loads(item.get("rule_trace_json") or "[]")
            item["raw_payload"] = json.loads(item.get("raw_payload_json") or "{}")
            result.append(item)
        return result

    def list_reconcile_links(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM reconcile_links ORDER BY id ASC"
        ).fetchall()
        return [dict(r) for r in rows]

    def list_subscriptions(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM subscription_candidates ORDER BY est_annual_cny_cents DESC, id ASC"
        ).fetchall()
        result: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["evidence_tx_ids"] = json.loads(item.get("evidence_tx_ids_json") or "[]")
            item["recharged_after_cancel"] = bool(item["recharged_after_cancel"])
            result.append(item)
        return result

    def get_subscription(self, sub_id: int) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM subscription_candidates WHERE id = ?",
            (sub_id,),
        ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["evidence_tx_ids"] = json.loads(item.get("evidence_tx_ids_json") or "[]")
        item["recharged_after_cancel"] = bool(item["recharged_after_cancel"])
        return item

    def list_months(self) -> list[str]:
        rows = self.conn.execute(
            "SELECT DISTINCT substr(tx_time, 1, 7) AS m FROM raw_transactions ORDER BY m DESC"
        ).fetchall()
        return [r["m"] for r in rows if r["m"]]

    def save_csv_template(
        self, *, name: str, headers: list[str], mapping: dict[str, Any]
    ) -> int:
        signature = "|".join(h.strip() for h in headers)
        now_iso = _utc_now_iso()
        with self.conn:
            cur = self.conn.execute(
                """
                INSERT INTO csv_mapping_templates (name, headers_signature, mapping_json, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    headers_signature = excluded.headers_signature,
                    mapping_json = excluded.mapping_json,
                    created_at = excluded.created_at
                """,
                (name, signature, json.dumps(mapping, ensure_ascii=False), now_iso),
            )
            return int(cur.lastrowid)

    def list_csv_templates(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM csv_mapping_templates ORDER BY id DESC"
        ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["mapping"] = json.loads(item["mapping_json"])
            out.append(item)
        return out

    def delete_csv_template(self, template_id: int) -> bool:
        with self.conn:
            cur = self.conn.execute(
                "DELETE FROM csv_mapping_templates WHERE id = ?", (template_id,)
            )
            return cur.rowcount > 0

    def list_merchant_category_rules(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM merchant_category_rules ORDER BY updated_at DESC, id DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_merchant_category_map(self) -> dict[str, str]:
        rows = self.conn.execute(
            "SELECT norm_merchant, category FROM merchant_category_rules"
        ).fetchall()
        return {str(r["norm_merchant"]): str(r["category"]) for r in rows}

    def upsert_merchant_category_rule(self, norm_merchant: str, category: str) -> int:
        now_iso = _utc_now_iso()
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO merchant_category_rules (norm_merchant, category, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(norm_merchant) DO UPDATE SET
                    category = excluded.category,
                    updated_at = excluded.updated_at
                """,
                (norm_merchant.strip(), category.strip(), now_iso),
            )
            row = self.conn.execute(
                "SELECT id FROM merchant_category_rules WHERE norm_merchant = ?",
                (norm_merchant.strip(),),
            ).fetchone()
            return int(row["id"]) if row else 0

    def delete_merchant_category_rule(self, rule_id: int) -> bool:
        with self.conn:
            cur = self.conn.execute(
                "DELETE FROM merchant_category_rules WHERE id = ?", (rule_id,)
            )
            return cur.rowcount > 0

    def list_category_budgets(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM category_budgets ORDER BY category ASC"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_category_budget_map(self) -> dict[str, int]:
        rows = self.conn.execute(
            "SELECT category, monthly_limit_cents FROM category_budgets"
        ).fetchall()
        return {str(r["category"]): int(r["monthly_limit_cents"]) for r in rows}

    def upsert_category_budget(self, category: str, monthly_limit_cents: int) -> None:
        now_iso = _utc_now_iso()
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO category_budgets (category, monthly_limit_cents, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(category) DO UPDATE SET
                    monthly_limit_cents = excluded.monthly_limit_cents,
                    updated_at = excluded.updated_at
                """,
                (category.strip(), int(monthly_limit_cents), now_iso),
            )

    def delete_category_budget(self, category: str) -> bool:
        with self.conn:
            cur = self.conn.execute(
                "DELETE FROM category_budgets WHERE category = ?", (category.strip(),)
            )
            return cur.rowcount > 0

    def list_custom_categories(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM custom_categories ORDER BY id ASC"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_custom_category_names(self) -> list[str]:
        rows = self.conn.execute(
            "SELECT name FROM custom_categories ORDER BY id ASC"
        ).fetchall()
        return [str(r["name"]) for r in rows]

    def add_custom_category(self, name: str) -> tuple[dict[str, Any], bool]:
        cleaned = name.strip()
        existing = self.conn.execute(
            "SELECT * FROM custom_categories WHERE name = ?", (cleaned,)
        ).fetchone()
        if existing is not None:
            return dict(existing), False
        now_iso = _utc_now_iso()
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO custom_categories (name, created_at) VALUES (?, ?)",
                (cleaned, now_iso),
            )
            row = self.conn.execute(
                "SELECT * FROM custom_categories WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
        return (dict(row) if row is not None else {"name": cleaned, "created_at": now_iso}), True

    def delete_custom_category(self, name: str) -> bool:
        cleaned = name.strip()
        with self.conn:
            cur = self.conn.execute(
                "DELETE FROM custom_categories WHERE name = ?", (cleaned,)
            )
            if cur.rowcount == 0:
                return False
            self.conn.execute(
                "DELETE FROM category_budgets WHERE category = ?", (cleaned,)
            )
            self.conn.execute(
                "DELETE FROM merchant_category_rules WHERE category = ?", (cleaned,)
            )
            self.conn.execute(
                "DELETE FROM keyword_category_rules WHERE category = ?", (cleaned,)
            )
            self.conn.execute(
                "DELETE FROM review_overrides WHERE target_type = 'tx_cat' AND decision = ?",
                (cleaned,),
            )
            return True

    def list_keyword_category_rules(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM keyword_category_rules ORDER BY LENGTH(keyword) DESC, id DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    def upsert_keyword_category_rule(self, keyword: str, category: str) -> int:
        kw = keyword.strip()
        cat = category.strip()
        now_iso = _utc_now_iso()
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO keyword_category_rules (keyword, category, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(keyword) DO UPDATE SET
                    category = excluded.category,
                    updated_at = excluded.updated_at
                """,
                (kw, cat, now_iso),
            )
            row = self.conn.execute(
                "SELECT id FROM keyword_category_rules WHERE keyword = ?",
                (kw,),
            ).fetchone()
            return int(row["id"]) if row else 0

    def delete_keyword_category_rule(self, rule_id: int) -> bool:
        with self.conn:
            cur = self.conn.execute(
                "DELETE FROM keyword_category_rules WHERE id = ?", (rule_id,)
            )
            return cur.rowcount > 0

    # --- Local-model category suggestions (kept across ledger resets, like rules) ---

    def list_ai_suggestion_keys(self) -> set[str]:
        rows = self.conn.execute("SELECT merchant_key FROM ai_category_suggestions").fetchall()
        return {str(r["merchant_key"]) for r in rows}

    def insert_ai_suggestion(
        self, merchant_key: str, sample_merchant: str, sample_product: str,
        suggested_category: str, model: str, status: str,
    ) -> None:
        now = _utc_now_iso()
        with self.conn:
            self.conn.execute(
                """INSERT INTO ai_category_suggestions
                   (merchant_key, sample_merchant, sample_product, suggested_category, model, status, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(merchant_key) DO UPDATE SET
                     sample_merchant = excluded.sample_merchant, sample_product = excluded.sample_product,
                     suggested_category = excluded.suggested_category, model = excluded.model,
                     status = excluded.status, updated_at = excluded.updated_at""",
                (merchant_key, sample_merchant, sample_product, suggested_category, model, status, now, now),
            )

    def list_ai_suggestions(self, status: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM ai_category_suggestions"
        params: tuple[Any, ...] = ()
        if status:
            sql += " WHERE status = ?"
            params = (status,)
        return [dict(r) for r in self.conn.execute(sql + " ORDER BY id", params).fetchall()]

    def get_ai_suggestion(self, suggestion_id: int) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM ai_category_suggestions WHERE id = ?", (suggestion_id,)
        ).fetchone()
        return dict(row) if row else None

    def set_ai_suggestion_status(self, suggestion_id: int, status: str) -> bool:
        with self.conn:
            cur = self.conn.execute(
                "UPDATE ai_category_suggestions SET status = ?, updated_at = ? WHERE id = ?",
                (status, _utc_now_iso(), suggestion_id),
            )
        return cur.rowcount > 0
