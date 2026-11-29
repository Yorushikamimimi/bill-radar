"""Strictly read-only offline CLI and helpers for bill-radar AI Q&A."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from bill_radar.config import DEFAULT_DB_PATH
from bill_radar.db.repository import LedgerRepository
from bill_radar.engine.display import extract_display_info
from bill_radar.export.reporter import compute_overview_data, export_markdown_report


def _format_yuan(cents: int) -> str:
    return f"{int(cents) / 100:.2f}"


def _sanitize_tsv_cell(value: Any) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())


def _is_active_expense(tx: dict[str, Any]) -> bool:
    if tx.get("direction") != "expense":
        return False
    if tx.get("accounting_role") not in ("net_expense", "prepaid_transit", "fixed_large"):
        return False
    return int(tx.get("effective_cny_cents") or 0) > 0 or (tx.get("user_flag") or "") == "fixed_large"


def _matches_role(tx: dict[str, Any], role: str) -> bool:
    if role == "all":
        return True
    if role == "excluded":
        return str(tx.get("accounting_role") or "").startswith("excluded")
    if role == "pending":
        return bool(tx.get("is_pending_review"))
    if role == "active_expense":
        return _is_active_expense(tx)
    return tx.get("accounting_role") == role


def _enrich_transaction(tx: dict[str, Any]) -> dict[str, Any]:
    item = dict(tx)
    raw_payload = item.get("raw_payload")
    if not isinstance(raw_payload, dict):
        raw_payload = json.loads(item.get("raw_payload_json") or "{}")
    product = str(raw_payload.get("product", "") or "")
    disp = extract_display_info(
        str(item.get("raw_merchant") or ""),
        str(item.get("norm_merchant") or ""),
        product,
    )
    item["raw_payload"] = raw_payload
    item["product"] = product
    item["display_info"] = disp
    item.update(disp)
    return item


def build_summary_data(repo: LedgerRepository, *, month: str = "all") -> dict[str, Any]:
    """Build Layer-1 organized ledger summary for the target month or all months."""
    months = repo.list_months()
    batches = [
        {
            "id": int(b["id"]),
            "file_name": b["file_name"],
            "channel": b["channel"],
            "row_count": int(b["row_count"]),
            "inserted_count": int(b["inserted_count"]),
            "skipped_dup_count": int(b["skipped_dup_count"]),
            "imported_at": b["imported_at"],
        }
        for b in repo.list_import_batches()
    ]

    overview = dict(compute_overview_data(repo, month=month))
    overview["net_expense_yuan"] = _format_yuan(overview["net_expense_cents"])
    overview["raw_expense_yuan"] = _format_yuan(overview["raw_expense_cents"])
    overview["excluded_total_yuan"] = _format_yuan(overview["excluded_total_cents"])
    overview["excluded_invalid_internal_yuan"] = _format_yuan(
        overview["excluded_invalid_internal_cents"]
    )
    overview["excluded_dup_yuan"] = _format_yuan(overview["excluded_dup_cents"])
    overview["excluded_prepaid_yuan"] = _format_yuan(overview["excluded_prepaid_cents"])
    overview["excluded_user_yuan"] = _format_yuan(overview["excluded_user_cents"])
    overview["excluded_fixed_large_yuan"] = _format_yuan(overview["excluded_fixed_large_cents"])
    overview["refund_and_aa_offset_yuan"] = _format_yuan(overview["refund_and_aa_offset_cents"])
    overview["active_subscriptions_monthly_yuan"] = _format_yuan(
        overview["active_subscriptions_monthly_cents"]
    )
    overview["active_subscriptions_annual_yuan"] = _format_yuan(
        overview["active_subscriptions_annual_cents"]
    )
    overview["unclassified_total_yuan"] = _format_yuan(overview["unclassified_total_cents"])

    subscriptions = repo.list_subscriptions()
    overrides = repo.get_all_overrides()
    pending_reviews: list[dict[str, Any]] = []
    for lnk in repo.list_reconcile_links():
        if lnk.get("confidence") != "medium":
            continue
        if lnk.get("link_key") in overrides:
            continue
        pending_reviews.append(
            {
                "link_key": lnk["link_key"],
                "link_type": lnk["link_type"],
                "rule_id": lnk["rule_id"],
                "reason_text": lnk["reason_text"],
                "primary_tx_id": int(lnk["primary_tx_id"]),
                "secondary_tx_id": int(lnk["secondary_tx_id"]),
                "offset_cny_cents": int(lnk["offset_cny_cents"]),
            }
        )

    custom_categories = repo.get_custom_category_names()
    merchant_rules = repo.list_merchant_category_rules()
    keyword_rules = repo.list_keyword_category_rules()

    return {
        "month": month,
        "months": months,
        "batches": batches,
        "overview": overview,
        "subscriptions": subscriptions,
        "pending_reviews": pending_reviews,
        "user_rules_summary": {
            "custom_categories_count": len(custom_categories),
            "custom_categories": custom_categories,
            "merchant_rules_count": len(merchant_rules),
            "merchant_rules": merchant_rules,
            "keyword_rules_count": len(keyword_rules),
            "keyword_rules": keyword_rules,
        },
    }


def render_summary_markdown(repo: LedgerRepository, *, month: str = "all") -> str:
    """Render Markdown overview report plus scope, toggle, and unclassified appendix."""
    base_md = export_markdown_report(repo, month=month).rstrip()
    summary = build_summary_data(repo, month=month)
    ov = summary["overview"]
    months_str = "、".join(summary["months"]) if summary["months"] else "无"
    unclassified_top = ov.get("unclassified_merchants", [])[:5]
    unclassified_names = (
        "、".join(
            f"{m['norm_merchant']}(¥{_format_yuan(m['total_cents'])})" for m in unclassified_top
        )
        if unclassified_top
        else "无"
    )
    appendix = [
        "",
        "## 五、问答核查补充元数据",
        "",
        f"- **已导入月份**：{months_str}",
        f"- **开关口径**：不计入交通/储值卡预充值=`{ov['exclude_prepaid_transit']}`；不计入固定大额=`{ov['exclude_fixed_large']}`",
        (
            f"- **未分类（其他消费）**：共 ¥{ov['unclassified_total_yuan']}（占净花销 {ov['unclassified_share_pct']}%），"
            f"Top 商户：{unclassified_names}"
        ),
        f"- **待复核灰色项**：{len(summary['pending_reviews'])} 条",
        (
            f"- **用户自定义规则**：自定义分类 {summary['user_rules_summary']['custom_categories_count']} 个，"
            f"商户记忆 {summary['user_rules_summary']['merchant_rules_count']} 条，"
            f"关键词规则 {summary['user_rules_summary']['keyword_rules_count']} 条"
        ),
    ]
    return base_md + "\n" + "\n".join(appendix) + "\n"


def query_transactions_data(
    repo: LedgerRepository,
    *,
    month: str = "all",
    from_date: str = "",
    to_date: str = "",
    channel: str = "all",
    direction: str = "all",
    role: str = "all",
    category: str = "all",
    q: str = "",
    min_yuan: float | None = None,
    max_yuan: float | None = None,
    sort: str = "time_desc",
    limit: int = 0,
) -> dict[str, Any]:
    """Filter, sort, and summarize transactions strictly from read-only repository."""
    rows = repo.list_joined_transactions(month=month)
    needle = q.strip().lower()
    min_cents = round(min_yuan * 100) if min_yuan is not None else None
    max_cents = round(max_yuan * 100) if max_yuan is not None else None

    matched: list[dict[str, Any]] = []
    for raw_tx in rows:
        tx = _enrich_transaction(raw_tx)
        tx_date = str(tx.get("tx_time") or "")[:10]
        if from_date and tx_date < from_date:
            continue
        if to_date and tx_date > to_date:
            continue
        if channel != "all" and tx.get("channel") != channel:
            continue
        if direction != "all" and tx.get("direction") != direction:
            continue
        if not _matches_role(tx, role):
            continue
        if category != "all" and (tx.get("category") or "其他消费") != category:
            continue

        eff_cents = int(tx.get("effective_cny_cents") or 0)
        base_cents = int(tx.get("effective_cny_base_cents") or 0)
        cmp_cents = eff_cents if eff_cents > 0 else base_cents
        if min_cents is not None and cmp_cents < min_cents:
            continue
        if max_cents is not None and cmp_cents > max_cents:
            continue

        if needle:
            hay = " ".join(
                [
                    str(tx.get("raw_merchant") or ""),
                    str(tx.get("norm_merchant") or ""),
                    str(tx.get("display_title") or ""),
                    str(tx.get("product") or ""),
                    str(tx.get("raw_remark") or ""),
                    str(tx.get("tx_type") or ""),
                    str(tx.get("payment_method") or ""),
                    str(tx.get("category") or ""),
                ]
            ).lower()
            if needle not in hay:
                continue

        matched.append(tx)

    if sort == "time_asc":
        matched.sort(key=lambda t: (str(t.get("tx_time") or ""), int(t["id"])))
    elif sort == "amount_desc":
        matched.sort(
            key=lambda t: (
                int(t.get("effective_cny_cents") or 0)
                if int(t.get("effective_cny_cents") or 0) > 0
                else int(t.get("effective_cny_base_cents") or 0),
                str(t.get("tx_time") or ""),
                int(t["id"]),
            ),
            reverse=True,
        )
    else:
        matched.sort(key=lambda t: (str(t.get("tx_time") or ""), int(t["id"])), reverse=True)

    sum_net_cents = sum(int(t.get("effective_cny_cents") or 0) for t in matched)
    sum_base_cents = sum(int(t.get("effective_cny_base_cents") or 0) for t in matched)

    role_breakdown: dict[str, dict[str, Any]] = {}
    for t in matched:
        r_key = str(t.get("accounting_role") or "unknown")
        bucket = role_breakdown.setdefault(
            r_key,
            {"count": 0, "net_cny_cents": 0, "net_cny_yuan": "0.00", "base_cny_cents": 0},
        )
        bucket["count"] += 1
        bucket["net_cny_cents"] += int(t.get("effective_cny_cents") or 0)
        bucket["base_cny_cents"] += int(t.get("effective_cny_base_cents") or 0)
    for bucket in role_breakdown.values():
        bucket["net_cny_yuan"] = _format_yuan(bucket["net_cny_cents"])

    returned = matched[:limit] if limit > 0 else matched
    summary = {
        "matched_count": len(matched),
        "returned_count": len(returned),
        "sum_net_cny_cents": sum_net_cents,
        "sum_net_cny_yuan": _format_yuan(sum_net_cents),
        "sum_base_cny_cents": sum_base_cents,
        "sum_base_cny_yuan": _format_yuan(sum_base_cents),
        "role_breakdown": role_breakdown,
    }
    return {"summary": summary, "transactions": returned}


def render_transactions_tsv(result: dict[str, Any]) -> str:
    """Format transactions query result as TSV preceded by `# summary:` JSON line."""
    lines = [
        f"# summary: {json.dumps(result['summary'], ensure_ascii=False, separators=(',', ':'))}",
        "\t".join(
            [
                "id",
                "tx_time",
                "channel",
                "direction",
                "accounting_role",
                "net_cny",
                "base_cny",
                "orig_amt",
                "category",
                "category_source",
                "user_flag",
                "display_title",
                "platform_tag",
                "raw_merchant",
                "product",
                "raw_remark",
                "tx_type",
                "payment_method",
            ]
        ),
    ]
    for tx in result["transactions"]:
        net_str = _format_yuan(int(tx.get("effective_cny_cents") or 0))
        base_str = _format_yuan(int(tx.get("effective_cny_base_cents") or 0))
        orig_str = f"{tx.get('orig_currency', 'CNY')} {_format_yuan(int(tx.get('orig_amount_cents') or 0))}"
        row = [
            tx.get("id"),
            tx.get("tx_time"),
            tx.get("channel"),
            tx.get("direction"),
            tx.get("accounting_role"),
            net_str,
            base_str,
            orig_str,
            tx.get("category"),
            tx.get("category_source"),
            tx.get("user_flag"),
            tx.get("display_title"),
            tx.get("platform_tag"),
            tx.get("raw_merchant"),
            tx.get("product"),
            tx.get("raw_remark"),
            tx.get("tx_type"),
            tx.get("payment_method"),
        ]
        lines.append("\t".join(_sanitize_tsv_cell(c) for c in row))
    return "\n".join(lines) + "\n"


def inspect_transactions_data(repo: LedgerRepository, tx_ids: list[int]) -> dict[str, Any]:
    """Inspect full raw payload, rule trace, and reconcile links for specific transaction IDs."""
    all_txs = repo.list_joined_transactions(month="all")
    by_id = {int(t["id"]): _enrich_transaction(t) for t in all_txs}
    links = repo.list_reconcile_links()

    links_by_tx: dict[int, list[dict[str, Any]]] = {}
    for lnk in links:
        links_by_tx.setdefault(int(lnk["primary_tx_id"]), []).append(lnk)
        links_by_tx.setdefault(int(lnk["secondary_tx_id"]), []).append(lnk)

    inspected: list[dict[str, Any]] = []
    missing_ids: list[int] = []
    for tid in tx_ids:
        tx = by_id.get(int(tid))
        if tx is None:
            missing_ids.append(int(tid))
            continue

        connected_links: list[dict[str, Any]] = []
        for lnk in links_by_tx.get(int(tid), []):
            p_id = int(lnk["primary_tx_id"])
            s_id = int(lnk["secondary_tx_id"])
            other_id = s_id if p_id == int(tid) else p_id
            other_tx = by_id.get(other_id)
            counterpart = None
            if other_tx is not None:
                counterpart = {
                    "id": int(other_tx["id"]),
                    "tx_time": other_tx["tx_time"],
                    "channel": other_tx["channel"],
                    "direction": other_tx["direction"],
                    "raw_merchant": other_tx["raw_merchant"],
                    "effective_cny_base_cents": int(other_tx.get("effective_cny_base_cents") or 0),
                    "accounting_role": other_tx["accounting_role"],
                }
            connected_links.append(
                {
                    "id": int(lnk["id"]),
                    "link_key": lnk["link_key"],
                    "link_type": lnk["link_type"],
                    "role_in_link": "primary" if p_id == int(tid) else "secondary",
                    "primary_tx_id": p_id,
                    "secondary_tx_id": s_id,
                    "offset_cny_cents": int(lnk["offset_cny_cents"]),
                    "confidence": lnk["confidence"],
                    "rule_id": lnk["rule_id"],
                    "reason_text": lnk["reason_text"],
                    "counterpart": counterpart,
                }
            )

        inspected.append(
            {
                "id": int(tx["id"]),
                "batch_id": int(tx["batch_id"]),
                "fingerprint": tx["fingerprint"],
                "channel": tx["channel"],
                "account_label": tx["account_label"],
                "external_tx_id": tx["external_tx_id"],
                "tx_time": tx["tx_time"],
                "post_time": tx["post_time"],
                "direction": tx["direction"],
                "orig_currency": tx["orig_currency"],
                "orig_amount_cents": int(tx["orig_amount_cents"]),
                "cny_amount_cents": int(tx["cny_amount_cents"]),
                "raw_merchant": tx["raw_merchant"],
                "norm_merchant": tx["norm_merchant"],
                "product": tx["product"],
                "tx_type": tx["tx_type"],
                "payment_method": tx["payment_method"],
                "raw_status": tx["raw_status"],
                "raw_remark": tx["raw_remark"],
                "raw_payload": tx["raw_payload"],
                "effective_state": {
                    "accounting_role": tx["accounting_role"],
                    "effective_cny_cents": int(tx.get("effective_cny_cents") or 0),
                    "effective_cny_base_cents": int(tx.get("effective_cny_base_cents") or 0),
                    "category": tx["category"],
                    "category_source": tx["category_source"],
                    "user_flag": tx["user_flag"],
                    "is_pending_review": bool(tx["is_pending_review"]),
                    "effective_fx_rate": tx["effective_fx_rate"],
                    "effective_fx_source": tx["effective_fx_source"],
                },
                "display_info": tx["display_info"],
                "rule_trace": tx.get("rule_trace") or [],
                "reconcile_links": connected_links,
            }
        )

    return {"transactions": inspected, "missing_ids": missing_ids}


def query_merchants_data(
    repo: LedgerRepository,
    *,
    month: str = "all",
    role: str = "active_expense",
    q: str = "",
    limit: int = 50,
) -> dict[str, Any]:
    """Aggregate transactions by sub-merchant key (when aggregator) or normalized merchant."""
    rows = repo.list_joined_transactions(month=month)
    needle = q.strip().lower()
    groups: dict[str, dict[str, Any]] = {}

    for raw_tx in rows:
        tx = _enrich_transaction(raw_tx)
        if not _matches_role(tx, role):
            continue

        disp = tx["display_info"]
        merchant_key = str(disp.get("sub_merchant_key") or "").strip()
        if not merchant_key:
            merchant_key = (
                str(tx.get("norm_merchant") or "").strip()
                or str(tx.get("raw_merchant") or "").strip()
                or "未知商户"
            )

        bucket = groups.setdefault(
            merchant_key,
            {
                "merchant_key": merchant_key,
                "display_title": str(disp.get("display_title") or merchant_key),
                "platform_tag": str(disp.get("platform_tag") or ""),
                "tx_count": 0,
                "sum_net_cny_cents": 0,
                "sum_base_cny_cents": 0,
                "_categories": set(),
                "_raw_merchants": [],
                "_raw_merchants_seen": set(),
                "_products": [],
                "_products_seen": set(),
                "first_time": str(tx.get("tx_time") or ""),
                "last_time": str(tx.get("tx_time") or ""),
            },
        )
        bucket["tx_count"] += 1
        bucket["sum_net_cny_cents"] += int(tx.get("effective_cny_cents") or 0)
        bucket["sum_base_cny_cents"] += int(tx.get("effective_cny_base_cents") or 0)
        bucket["_categories"].add(str(tx.get("category") or "其他消费"))

        raw_m = str(tx.get("raw_merchant") or "").strip()
        if raw_m and raw_m not in bucket["_raw_merchants_seen"]:
            bucket["_raw_merchants_seen"].add(raw_m)
            bucket["_raw_merchants"].append(raw_m)

        prod = str(tx.get("product") or "").strip()
        if prod and prod not in bucket["_products_seen"]:
            bucket["_products_seen"].add(prod)
            bucket["_products"].append(prod)

        tx_time = str(tx.get("tx_time") or "")
        if tx_time and (not bucket["first_time"] or tx_time < bucket["first_time"]):
            bucket["first_time"] = tx_time
        if tx_time and tx_time > bucket["last_time"]:
            bucket["last_time"] = tx_time

    matched_groups: list[dict[str, Any]] = []
    for bucket in groups.values():
        cats = sorted(bucket["_categories"])
        raw_ms = bucket["_raw_merchants"]
        prods = bucket["_products"]
        if needle:
            hay = " ".join(
                [
                    bucket["merchant_key"],
                    bucket["display_title"],
                    bucket["platform_tag"],
                    *cats,
                    *raw_ms,
                    *prods,
                ]
            ).lower()
            if needle not in hay:
                continue

        matched_groups.append(
            {
                "merchant_key": bucket["merchant_key"],
                "display_title": bucket["display_title"],
                "platform_tag": bucket["platform_tag"],
                "tx_count": bucket["tx_count"],
                "sum_net_cny_cents": bucket["sum_net_cny_cents"],
                "sum_net_cny_yuan": _format_yuan(bucket["sum_net_cny_cents"]),
                "sum_base_cny_cents": bucket["sum_base_cny_cents"],
                "sum_base_cny_yuan": _format_yuan(bucket["sum_base_cny_cents"]),
                "categories": cats,
                "sample_raw_merchants": raw_ms[:3],
                "sample_products": prods[:3],
                "first_time": bucket["first_time"],
                "last_time": bucket["last_time"],
            }
        )

    matched_groups.sort(
        key=lambda g: (g["sum_net_cny_cents"], g["sum_base_cny_cents"], g["tx_count"]),
        reverse=True,
    )

    returned = matched_groups[:limit] if limit > 0 else matched_groups
    total_net_cents = sum(g["sum_net_cny_cents"] for g in matched_groups)
    total_base_cents = sum(g["sum_base_cny_cents"] for g in matched_groups)
    total_tx_count = sum(g["tx_count"] for g in matched_groups)

    summary = {
        "matched_groups": len(matched_groups),
        "returned_groups": len(returned),
        "total_tx_count": total_tx_count,
        "sum_net_cny_cents": total_net_cents,
        "sum_net_cny_yuan": _format_yuan(total_net_cents),
        "sum_base_cny_cents": total_base_cents,
        "sum_base_cny_yuan": _format_yuan(total_base_cents),
    }
    return {"summary": summary, "merchants": returned}


def render_merchants_tsv(result: dict[str, Any]) -> str:
    """Format merchants aggregation result as TSV preceded by `# summary:` JSON line."""
    lines = [
        f"# summary: {json.dumps(result['summary'], ensure_ascii=False, separators=(',', ':'))}",
        "\t".join(
            [
                "merchant_key",
                "display_title",
                "platform_tag",
                "tx_count",
                "sum_net_cny",
                "sum_base_cny",
                "categories",
                "sample_raw_merchants",
                "sample_products",
                "first_time",
                "last_time",
            ]
        ),
    ]
    for m in result["merchants"]:
        row = [
            m["merchant_key"],
            m["display_title"],
            m["platform_tag"],
            m["tx_count"],
            m["sum_net_cny_yuan"],
            m["sum_base_cny_yuan"],
            " | ".join(m["categories"]),
            " | ".join(m["sample_raw_merchants"]),
            " | ".join(m["sample_products"]),
            m["first_time"],
            m["last_time"],
        ]
        lines.append("\t".join(_sanitize_tsv_cell(c) for c in row))
    return "\n".join(lines) + "\n"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m bill_radar.qa_query",
        description="bill-radar 严格只读离线账单查询工具（供个人账单问答 Agent 调用）",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite 账本路径（默认：{DEFAULT_DB_PATH}）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_sum = sub.add_parser("summary", help="第一阶段：读取项目整理的宏观概览、分类、订阅与待复核摘要")
    p_sum.add_argument("--month", default="all", help="目标月份 YYYY-MM 或 all（默认 all）")
    p_sum.add_argument(
        "--format",
        choices=("json", "markdown"),
        default="json",
        help="输出格式（默认 json）",
    )

    p_tx = sub.add_parser("transactions", help="第二阶段：拉取并筛选完整交易流水明细")
    p_tx.add_argument("--month", default="all", help="月份 YYYY-MM 或 all（默认 all）")
    p_tx.add_argument("--from", dest="from_date", default="", help="起始日期 YYYY-MM-DD（含）")
    p_tx.add_argument("--to", dest="to_date", default="", help="截止日期 YYYY-MM-DD（含）")
    p_tx.add_argument("--channel", default="all", help="渠道过滤，如 wechat/alipay/cmb_credit/overseas 或 all")
    p_tx.add_argument(
        "--direction",
        choices=("all", "expense", "income", "neutral"),
        default="all",
        help="交易方向过滤（默认 all）",
    )
    p_tx.add_argument(
        "--role",
        choices=(
            "all",
            "active_expense",
            "net_expense",
            "excluded",
            "pending",
            "fixed_large",
            "prepaid_transit",
            "net_income",
        ),
        default="all",
        help="账务角色过滤（默认 all，完整含被剔除记录）",
    )
    p_tx.add_argument("--category", default="all", help="消费分类过滤或 all")
    p_tx.add_argument("--q", default="", help="关键词模糊搜索（匹配商户/商品/备注/类型/支付方式/分类）")
    p_tx.add_argument("--min-yuan", type=float, default=None, help="最小金额（元）")
    p_tx.add_argument("--max-yuan", type=float, default=None, help="最大金额（元）")
    p_tx.add_argument(
        "--sort",
        choices=("time_desc", "time_asc", "amount_desc"),
        default="time_desc",
        help="排序方式（默认 time_desc）",
    )
    p_tx.add_argument("--limit", type=int, default=0, help="返回最大条数（0 表示不限制）")
    p_tx.add_argument(
        "--format",
        choices=("tsv", "json"),
        default="tsv",
        help="输出格式（默认 tsv）",
    )

    p_ins = sub.add_parser("inspect", help="查看指定交易 ID 的完整原始载荷、规则轨迹与对账关联")
    p_ins.add_argument("tx_ids", nargs="+", type=int, help="一个或多个交易 ID")

    p_mer = sub.add_parser("merchants", help="按标准化商户/聚合平台子店聚合统计支出")
    p_mer.add_argument("--month", default="all", help="月份 YYYY-MM 或 all（默认 all）")
    p_mer.add_argument(
        "--role",
        choices=("active_expense", "all"),
        default="active_expense",
        help="统计范围（默认 active_expense）",
    )
    p_mer.add_argument("--q", default="", help="商户/子店/商品/分类关键词过滤")
    p_mer.add_argument("--limit", type=int, default=50, help="返回最大商户组数（默认 50，0 表示不限）")
    p_mer.add_argument(
        "--format",
        choices=("tsv", "json"),
        default="tsv",
        help="输出格式（默认 tsv）",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        repo = LedgerRepository(args.db, readonly=True)
    except FileNotFoundError as exc:
        print(
            f"错误：{exc}。请先启动 bill-radar 并导入账单，或使用 --db 指定有效账本路径。",
            file=sys.stderr,
        )
        return 2

    try:
        if args.command == "summary":
            if args.format == "markdown":
                sys.stdout.write(render_summary_markdown(repo, month=args.month))
            else:
                data = build_summary_data(repo, month=args.month)
                sys.stdout.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        elif args.command == "transactions":
            result = query_transactions_data(
                repo,
                month=args.month,
                from_date=args.from_date,
                to_date=args.to_date,
                channel=args.channel,
                direction=args.direction,
                role=args.role,
                category=args.category,
                q=args.q,
                min_yuan=args.min_yuan,
                max_yuan=args.max_yuan,
                sort=args.sort,
                limit=max(0, int(args.limit)),
            )
            if args.format == "json":
                sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
            else:
                sys.stdout.write(render_transactions_tsv(result))
        elif args.command == "inspect":
            data = inspect_transactions_data(repo, args.tx_ids)
            sys.stdout.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        elif args.command == "merchants":
            result = query_merchants_data(
                repo,
                month=args.month,
                role=args.role,
                q=args.q,
                limit=max(0, int(args.limit)),
            )
            if args.format == "json":
                sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
            else:
                sys.stdout.write(render_merchants_tsv(result))
    finally:
        repo.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
