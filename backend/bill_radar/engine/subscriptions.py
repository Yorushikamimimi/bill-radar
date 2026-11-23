"""Subscription assassin radar: 3-layer detection (lexicon + cadence/drift + price-hike/recharged)."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from bill_radar.db.repository import LedgerRepository
from bill_radar.rules.loader import load_subscriptions_lexicon

_CADENCE_WINDOWS = (
    ("weekly", 6, 8, 4.33, 52.0),
    ("monthly", 26, 35, 1.0, 12.0),
    ("quarterly", 85, 95, 1.0 / 3.0, 4.0),
    ("yearly", 355, 375, 1.0 / 12.0, 1.0),
)
_DRIFT_TOLERANCE = 0.08
_PRICE_HIKE_THRESHOLD = 0.10


def _parse_date(ts: str) -> datetime:
    return datetime.strptime(ts[:10], "%Y-%m-%d")


def _clean_sub_text(tx: dict[str, Any]) -> str:
    payload = tx.get("raw_payload") or {}
    return " ".join(
        [
            str(tx.get("norm_merchant", "")),
            str(tx.get("raw_merchant", "")),
            str(payload.get("product", "")),
            str(tx.get("raw_remark", "")),
        ]
    ).upper()


def _detect_cadence(dates: list[datetime]) -> tuple[str, float, float] | None:
    if len(dates) < 2:
        return None
    intervals = [(dates[i] - dates[i - 1]).days for i in range(1, len(dates))]
    if any(gap <= 0 for gap in intervals):
        return None

    for cycle_name, low, high, monthly_mult, annual_mult in _CADENCE_WINDOWS:
        if all(low <= gap <= high for gap in intervals):
            return cycle_name, monthly_mult, annual_mult
    return None


def _amounts_consistent_or_hiked(txs: list[dict[str, Any]]) -> tuple[bool, float]:
    """Check whether recurring amounts fit ±8% drift OR represent a clear price hike."""
    same_currency = len({t["orig_currency"] for t in txs}) == 1
    values = [
        int(t["orig_amount_cents"]) if same_currency else int(t["effective_cny_cents"])
        for t in txs
    ]
    if not values or any(v <= 0 for v in values):
        return False, 0.0

    baseline = values[0]
    within_drift = all(abs(v - baseline) / baseline <= _DRIFT_TOLERANCE for v in values)
    if within_drift:
        return True, 0.0

    # Check price hike on latest charge compared to prior average
    if len(values) >= 2:
        prior = values[:-1]
        prior_avg = sum(prior) / len(prior)
        latest = values[-1]
        if prior_avg > 0:
            hike_ratio = (latest - prior_avg) / prior_avg
            # Allow stable prior + single latest price jump
            prior_consistent = all(abs(v - prior_avg) / prior_avg <= _DRIFT_TOLERANCE for v in prior)
            if prior_consistent and hike_ratio > _PRICE_HIKE_THRESHOLD:
                return True, round(hike_ratio * 100.0, 1)

    return False, 0.0


def _channel_label(tx: dict[str, Any]) -> str:
    if tx["channel"] == "wechat":
        return f"微信({tx['payment_method'] or '零钱'})"
    if tx["channel"] == "alipay":
        return f"支付宝({tx['payment_method'] or '余额'})"
    return tx["account_label"] or "银行卡/海外卡"


def recompute_subscriptions(repo: LedgerRepository) -> int:
    """Detect subscription assassins from effective expenses and persist into SQLite."""
    lexicon_cfg = load_subscriptions_lexicon()
    generic_kws = [str(k).upper() for k in lexicon_cfg.get("generic_keywords", [])]
    merchant_rules = lexicon_cfg.get("merchants", [])
    overrides = repo.get_all_overrides()

    joined = repo.list_joined_transactions()
    active_expenses = [
        tx
        for tx in joined
        if tx.get("accounting_role") in ("net_expense", "prepaid_transit")
        and int(tx.get("effective_cny_cents") or 0) > 0
    ]
    active_expenses.sort(key=lambda t: t["tx_time"])

    # Match lexicon rule if any
    def match_lexicon(tx: dict[str, Any]) -> dict[str, Any] | None:
        text = _clean_sub_text(tx)
        for rule in merchant_rules:
            for pat in rule.get("patterns", []):
                if str(pat).upper() in text:
                    return rule
        return None

    def has_generic_renewal_kw(tx: dict[str, Any]) -> bool:
        text = _clean_sub_text(tx)
        return any(kw in text for kw in generic_kws)

    # Group expenses by lexicon key (if matched) or norm_merchant
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    group_lex_rule: dict[str, dict[str, Any] | None] = {}

    for tx in active_expenses:
        lex = match_lexicon(tx)
        group_key = f"lex:{lex['key']}" if lex else f"merchant:{tx['norm_merchant']}"
        grouped[group_key].append(tx)
        group_lex_rule[group_key] = lex

    candidates: list[dict[str, Any]] = []

    for group_key, txs in grouped.items():
        lex_rule = group_lex_rule[group_key]
        is_lexicon = lex_rule is not None or any(has_generic_renewal_kw(t) for t in txs)

        dates = [_parse_date(t["tx_time"]) for t in txs]
        cadence_info = _detect_cadence(dates)
        is_cadence = False
        price_hike_pct = 0.0

        if cadence_info is not None:
            consistent, hike_pct = _amounts_consistent_or_hiked(txs)
            if consistent:
                is_cadence = True
                price_hike_pct = hike_pct

        if not is_lexicon and not is_cadence:
            continue

        if is_lexicon and is_cadence:
            detection_source = "both"
        elif is_lexicon:
            detection_source = "lexicon"
        else:
            detection_source = "cadence"

        # Cycle & annualized estimate
        if cadence_info is not None:
            billing_cycle, monthly_mult, annual_mult = cadence_info
        else:
            # Infer likely cycle for single-month lexicon hits
            full_text = " ".join(_clean_sub_text(t) for t in txs)
            if any(k in full_text for k in ("年卡", "YEAR", "ANNUAL", "88VIP")):
                billing_cycle, monthly_mult, annual_mult = "yearly", 1.0 / 12.0, 1.0
            else:
                billing_cycle, monthly_mult, annual_mult = "monthly", 1.0, 12.0

        latest_tx = txs[-1]
        latest_cny = int(latest_tx["effective_cny_cents"])
        avg_orig_cents = round(sum(int(t["orig_amount_cents"]) for t in txs) / len(txs))
        est_monthly_cny = round(latest_cny * monthly_mult)
        est_annual_cny = round(latest_cny * annual_mult)

        last_date = latest_tx["tx_time"][:10]
        cycle_days = {"weekly": 7, "monthly": 30, "quarterly": 90, "yearly": 365}.get(billing_cycle, 30)
        next_expected = (_parse_date(last_date) + timedelta(days=cycle_days)).strftime("%Y-%m-%d")

        norm_merchant = latest_tx["norm_merchant"]
        display_name = (
            str(lex_rule["display_name"])
            if lex_rule
            else re.sub(r"\s+", " ", norm_merchant).strip()
        )
        sub_key = lex_rule["key"] if lex_rule else norm_merchant
        unsubscribe_hint = (
            str(lex_rule.get("unsubscribe_hint", ""))
            if lex_rule
            else "请前往对应支付渠道（微信/支付宝自动续费或银行卡官网账户）检查并取消续费"
        )

        override = overrides.get(f"sub:{sub_key}")
        status = override["decision"] if override else "active"
        recharged_after_cancel = False
        if status == "cancelled" and override:
            cancel_cutoff = str(override.get("payload", {}).get("cancelled_after_date") or override["updated_at"][:10])
            if last_date > cancel_cutoff:
                recharged_after_cancel = True

        channels = sorted({_channel_label(t) for t in txs})
        candidates.append(
            {
                "sub_key": sub_key,
                "norm_merchant": norm_merchant,
                "display_name": display_name,
                "billing_cycle": billing_cycle,
                "avg_orig_cents": avg_orig_cents,
                "orig_currency": latest_tx["orig_currency"],
                "est_monthly_cny_cents": est_monthly_cny,
                "est_annual_cny_cents": est_annual_cny,
                "charge_count": len(txs),
                "last_charge_date": last_date,
                "next_expected_date": next_expected,
                "detection_source": detection_source,
                "price_hike_pct": price_hike_pct,
                "status": status,
                "recharged_after_cancel": recharged_after_cancel,
                "channel_summary": " / ".join(channels),
                "unsubscribe_hint": unsubscribe_hint,
                "evidence_tx_ids": [int(t["id"]) for t in txs],
            }
        )

    candidates.sort(key=lambda c: c["est_annual_cny_cents"], reverse=True)
    repo.replace_subscriptions(candidates)
    return len(candidates)
