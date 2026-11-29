"""Collect merchants the rule engine could not classify and ask a local model for suggestions."""

from __future__ import annotations

from typing import Any

from bill_radar.db.repository import LedgerRepository
from bill_radar.engine.display import extract_display_info
from bill_radar.engine.local_llm import UNSURE, CategorySuggester

FALLBACK_CATEGORY = "其他消费"
_ACTIVE_ROLES = ("net_expense", "prepaid_transit", "fixed_large")


def merchant_key_for(tx: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Same key the pipeline checks for merchant memory: sub-shop first, then merchant.

    Returns an empty key for a bare aggregator platform (e.g. 美团 without a sub-shop),
    because one rule there would lock every unrelated order on that platform.
    """
    product = str((tx.get("raw_payload") or {}).get("product", "") or "")
    disp = extract_display_info(str(tx.get("raw_merchant") or ""), str(tx.get("norm_merchant") or ""), product)
    if disp["sub_merchant_key"]:
        return str(disp["sub_merchant_key"]), disp
    if disp["is_aggregator"]:
        return "", disp
    return str(tx.get("norm_merchant") or "").strip(), disp


def collect_unclassified(repo: LedgerRepository, month: str = "all") -> list[dict[str, Any]]:
    """Group rule-fallback expenses by merchant key, biggest spend first."""
    groups: dict[str, dict[str, Any]] = {}
    for tx in repo.list_joined_transactions(month):
        if tx.get("direction") != "expense" or tx.get("accounting_role") not in _ACTIVE_ROLES:
            continue
        if tx.get("category") != FALLBACK_CATEGORY or tx.get("category_source") != "rule":
            continue
        key, disp = merchant_key_for(tx)
        if not key:
            continue
        product = str((tx.get("raw_payload") or {}).get("product", "") or "")
        g = groups.setdefault(
            key,
            {
                "merchant_key": key,
                "sample_merchant": str(disp["sub_merchant_label"] or tx.get("raw_merchant") or key),
                "sample_product": product,
                "tx_count": 0,
                "total_cents": 0,
            },
        )
        g["tx_count"] += 1
        g["total_cents"] += int(tx.get("effective_cny_cents") or 0)
        if not g["sample_product"] and product:
            g["sample_product"] = product
    return sorted(groups.values(), key=lambda g: (g["total_cents"], g["tx_count"]), reverse=True)


def generate_suggestions(
    repo: LedgerRepository,
    suggester: CategorySuggester,
    categories: list[str],
    *,
    month: str = "all",
    limit: int = 30,
) -> dict[str, Any]:
    """Ask the model once per not-yet-asked merchant; store every answer so it is never re-asked."""
    asked = repo.list_ai_suggestion_keys()
    todo = [g for g in collect_unclassified(repo, month) if g["merchant_key"] not in asked][:limit]
    suggested = unsure = 0
    for g in todo:
        category = suggester.suggest(g["sample_merchant"], g["sample_product"], categories)
        is_unsure = category == UNSURE
        repo.insert_ai_suggestion(
            g["merchant_key"], g["sample_merchant"], g["sample_product"],
            category, suggester.model, "unsure" if is_unsure else "pending",
        )
        unsure += is_unsure
        suggested += not is_unsure
    return {"asked": len(todo), "suggested": suggested, "unsure": unsure, "model": suggester.model}


def pending_with_stats(repo: LedgerRepository) -> list[dict[str, Any]]:
    """Pending suggestions whose merchant is still unclassified, with current spend."""
    live = {g["merchant_key"]: g for g in collect_unclassified(repo, "all")}
    items = []
    for s in repo.list_ai_suggestions("pending"):
        g = live.get(s["merchant_key"])
        if g is None:
            continue
        items.append({**s, "tx_count": g["tx_count"], "total_cents": g["total_cents"]})
    return sorted(items, key=lambda x: x["total_cents"], reverse=True)
