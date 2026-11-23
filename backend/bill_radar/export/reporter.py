"""Markdown and UTF-8-SIG CSV exporters for monthly net spend & subscription reports."""

from __future__ import annotations

import csv
import io
from collections import Counter, defaultdict
from typing import Any

from bill_radar.db.repository import LedgerRepository
from bill_radar.engine.display import extract_display_info, is_aggregator_merchant

_ROLE_LABELS = {
    "net_expense": "有效净支出",
    "net_income": "其他收入",
    "excluded_dup": "已剔除(跨渠道重复)",
    "excluded_invalid": "已剔除(关闭/失效/0元)",
    "excluded_internal": "已剔除(还款/内部流转)",
    "excluded_refunded": "已冲减(全额退款)",
    "excluded_user": "已剔除(人工标非消费)",
    "prepaid_transit": "交通/储值预充值",
    "fixed_large": "固定大额(房租等)",
}


def _aggregate_monthly_trend(all_txs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_month: dict[str, dict[str, Any]] = {}
    for tx in all_txs:
        if tx["direction"] != "expense":
            continue
        m = str(tx["tx_time"])[:7]
        if not m:
            continue
        bucket = by_month.setdefault(
            m,
            {
                "month": m,
                "net_expense_cents": 0,
                "raw_expense_cents": 0,
                "by_category": defaultdict(int),
            },
        )
        base = int(tx["effective_cny_base_cents"])
        eff = int(tx["effective_cny_cents"])
        role = tx["accounting_role"]
        bucket["raw_expense_cents"] += base
        if role in ("net_expense", "prepaid_transit", "fixed_large") and eff > 0:
            bucket["net_expense_cents"] += eff
            cat = tx["category"] or "其他消费"
            bucket["by_category"][cat] += eff

    out: list[dict[str, Any]] = []
    for m in sorted(by_month.keys()):
        b = by_month[m]
        out.append(
            {
                "month": m,
                "net_expense_cents": b["net_expense_cents"],
                "raw_expense_cents": b["raw_expense_cents"],
                "by_category": dict(b["by_category"]),
            }
        )
    return out


def compute_overview_data(
    repo: LedgerRepository,
    month: str = "all",
    large_threshold_cents: int = 30000,
) -> dict[str, Any]:
    """Compute exact integer-cent overview waterfall, categories, large expenses, merchants, and trends."""
    txs = repo.list_joined_transactions(month=month)
    all_txs = txs if month == "all" else repo.list_joined_transactions(month="all")
    subs = repo.list_subscriptions()
    exclude_prepaid = repo.get_setting_bool("exclude_prepaid_transit", default=False)
    exclude_fixed_large = repo.get_setting_bool("exclude_fixed_large", default=False)
    budgets_map = repo.get_category_budget_map()
    budgets_list = repo.list_category_budgets()

    raw_expense_cents = 0
    excluded_invalid_internal_cents = 0
    excluded_dup_cents = 0
    excluded_prepaid_cents = 0
    excluded_user_cents = 0
    excluded_fixed_large_cents = 0
    refund_and_aa_offset_cents = 0
    net_expense_cents = 0
    pending_review_count = 0
    fixed_large_count = 0

    cat_totals: dict[str, int] = {}
    cat_counts: dict[str, int] = {}
    channel_totals: dict[str, int] = {}

    large_pool: list[dict[str, Any]] = []
    unclassified_groups: dict[str, dict[str, Any]] = {}
    unclassified_total_cents = 0
    merchant_groups: dict[str, dict[str, Any]] = {}

    for tx in txs:
        if tx["is_pending_review"]:
            pending_review_count += 1
        if tx["direction"] != "expense":
            continue

        base = int(tx["effective_cny_base_cents"])
        eff = int(tx["effective_cny_cents"])
        role = tx["accounting_role"]
        user_flag = tx.get("user_flag") or ""
        raw_expense_cents += base

        if role == "fixed_large":
            fixed_large_count += 1

        if role in ("excluded_invalid", "excluded_internal"):
            excluded_invalid_internal_cents += base
        elif role == "excluded_dup":
            excluded_dup_cents += base
        elif role == "excluded_user":
            excluded_user_cents += base
        elif role == "prepaid_transit" and eff == 0:
            excluded_prepaid_cents += base
        elif role == "fixed_large" and eff == 0:
            excluded_fixed_large_cents += base
        else:
            offset = base - eff
            if offset > 0:
                refund_and_aa_offset_cents += offset
            net_expense_cents += eff
            if eff > 0:
                cat = tx["category"] or "其他消费"
                cat_totals[cat] = cat_totals.get(cat, 0) + eff
                cat_counts[cat] = cat_counts.get(cat, 0) + 1
                ch = tx["channel"]
                channel_totals[ch] = channel_totals.get(ch, 0) + eff

                norm_m = (tx["norm_merchant"] or tx["raw_merchant"] or "未知商户").strip()
                m_bucket = merchant_groups.setdefault(
                    norm_m,
                    {
                        "norm_merchant": norm_m,
                        "display_merchant": tx["raw_merchant"],
                        "cat_cents": Counter(),
                        "total_cents": 0,
                        "tx_count": 0,
                    },
                )
                m_bucket["total_cents"] += eff
                m_bucket["tx_count"] += 1
                m_bucket["cat_cents"][cat] += eff
                if len(tx["raw_merchant"]) >= len(m_bucket["display_merchant"]):
                    m_bucket["display_merchant"] = tx["raw_merchant"]

                if cat == "其他消费":
                    unclassified_total_cents += eff
                    u_bucket = unclassified_groups.setdefault(
                        norm_m,
                        {
                            "norm_merchant": norm_m,
                            "sample_raw_merchant": tx["raw_merchant"],
                            "total_cents": 0,
                            "tx_count": 0,
                            "latest_tx_time": tx["tx_time"],
                            "is_aggregator": is_aggregator_merchant(norm_m),
                        },
                    )
                    u_bucket["total_cents"] += eff
                    u_bucket["tx_count"] += 1
                    if tx["tx_time"] > u_bucket["latest_tx_time"]:
                        u_bucket["latest_tx_time"] = tx["tx_time"]
                        u_bucket["sample_raw_merchant"] = tx["raw_merchant"]

        if role in ("net_expense", "prepaid_transit", "fixed_large") and (
            eff > 0 or user_flag == "fixed_large"
        ):
            product_str = str((tx.get("raw_payload") or {}).get("product", ""))
            disp = extract_display_info(
                str(tx["raw_merchant"]),
                str(tx["norm_merchant"]),
                product_str,
            )
            large_pool.append(
                {
                    "id": int(tx["id"]),
                    "tx_time": tx["tx_time"],
                    "channel": tx["channel"],
                    "raw_merchant": tx["raw_merchant"],
                    "norm_merchant": tx["norm_merchant"],
                    "display_title": disp["display_title"],
                    "display_subtitle": disp["display_subtitle"],
                    "platform_tag": disp["platform_tag"],
                    "is_aggregator": disp["is_aggregator"],
                    "category": tx["category"] or "其他消费",
                    "accounting_role": role,
                    "user_flag": user_flag,
                    "effective_cny_cents": eff,
                    "effective_cny_base_cents": base,
                    "orig_currency": tx["orig_currency"],
                    "orig_amount_cents": int(tx["orig_amount_cents"]),
                    "raw_remark": tx["raw_remark"],
                    "product": product_str,
                    "is_excluded_by_toggle": role == "fixed_large" and eff == 0,
                }
            )

    active_subs = [s for s in subs if s["status"] == "active"]
    sub_monthly_cents = sum(int(s["est_monthly_cny_cents"]) for s in active_subs)
    sub_annual_cents = sum(int(s["est_annual_cny_cents"]) for s in active_subs)

    month_span = 1 if month != "all" else max(1, len({str(t["tx_time"])[:7] for t in txs if t["tx_time"]}))
    categories = []
    for k, v in sorted(cat_totals.items(), key=lambda kv: kv[1], reverse=True):
        monthly_avg = round(v / month_span)
        budget_cents = budgets_map.get(k)
        budget_used_pct = (
            round(monthly_avg / budget_cents * 100.0, 1)
            if budget_cents and budget_cents > 0
            else None
        )
        categories.append(
            {
                "category": k,
                "cents": v,
                "count": cat_counts.get(k, 0),
                "share_pct": round(v / net_expense_cents * 100.0, 1) if net_expense_cents > 0 else 0.0,
                "monthly_avg_cents": monthly_avg,
                "budget_cents": budget_cents,
                "budget_used_pct": budget_used_pct,
            }
        )

    # Also expose budgeted categories that happen to have 0 spend in current view
    seen_cats = {c["category"] for c in categories}
    for cat_name, limit_cents in budgets_map.items():
        if cat_name not in seen_cats:
            categories.append(
                {
                    "category": cat_name,
                    "cents": 0,
                    "count": 0,
                    "share_pct": 0.0,
                    "monthly_avg_cents": 0,
                    "budget_cents": limit_cents,
                    "budget_used_pct": 0.0,
                }
            )

    channels = [
        {"channel": k, "cents": v}
        for k, v in sorted(channel_totals.items(), key=lambda kv: kv[1], reverse=True)
    ]

    if large_threshold_cents > 0:
        large_filtered = [
            item
            for item in large_pool
            if item["effective_cny_base_cents"] >= large_threshold_cents or item["user_flag"] == "fixed_large"
        ]
        large_filtered.sort(
            key=lambda x: (x["effective_cny_base_cents"], x["tx_time"]),
            reverse=True,
        )
        large_expenses = large_filtered[:20]
    else:
        large_pool.sort(
            key=lambda x: (
                x["effective_cny_cents"] if x["effective_cny_cents"] > 0 else x["effective_cny_base_cents"],
                x["tx_time"],
            ),
            reverse=True,
        )
        large_expenses = large_pool[:10]

    unclassified_merchants = sorted(
        unclassified_groups.values(),
        key=lambda x: (x["total_cents"], x["tx_count"]),
        reverse=True,
    )[:15]
    unclassified_share_pct = (
        round(unclassified_total_cents / net_expense_cents * 100.0, 1) if net_expense_cents > 0 else 0.0
    )

    top_merchants = []
    for item in sorted(
        merchant_groups.values(),
        key=lambda x: (x["total_cents"], x["tx_count"]),
        reverse=True,
    )[:10]:
        primary_cat = item["cat_cents"].most_common(1)[0][0] if item["cat_cents"] else "其他消费"
        top_merchants.append(
            {
                "norm_merchant": item["norm_merchant"],
                "display_merchant": item["display_merchant"],
                "category": primary_cat,
                "total_cents": item["total_cents"],
                "tx_count": item["tx_count"],
                "avg_cents": round(item["total_cents"] / item["tx_count"]),
            }
        )

    waterfall = [
        {"step": "原始账单支出总额", "cents": raw_expense_cents, "kind": "total"},
        {"step": "剔除还款/内部/失效", "cents": -excluded_invalid_internal_cents, "kind": "deduct"},
        {"step": "剔除跨渠道重复", "cents": -excluded_dup_cents, "kind": "deduct"},
        {"step": "退款与AA冲正", "cents": -refund_and_aa_offset_cents, "kind": "deduct"},
    ]
    if excluded_prepaid_cents > 0:
        waterfall.append({"step": "剔除交通卡预充值", "cents": -excluded_prepaid_cents, "kind": "deduct"})
    if excluded_user_cents > 0:
        waterfall.append({"step": "剔除人工标非消费", "cents": -excluded_user_cents, "kind": "deduct"})
    if excluded_fixed_large_cents > 0:
        waterfall.append({"step": "剔除固定大额(房租等)", "cents": -excluded_fixed_large_cents, "kind": "deduct"})
    waterfall.append({"step": "本月真实净花销", "cents": net_expense_cents, "kind": "net"})

    excluded_total_cents = (
        excluded_invalid_internal_cents
        + excluded_dup_cents
        + excluded_prepaid_cents
        + excluded_user_cents
        + excluded_fixed_large_cents
        + refund_and_aa_offset_cents
    )

    return {
        "month": month,
        "month_span": month_span,
        "large_threshold_cents": large_threshold_cents,
        "exclude_prepaid_transit": exclude_prepaid,
        "exclude_fixed_large": exclude_fixed_large,
        "fixed_large_count": fixed_large_count,
        "raw_expense_cents": raw_expense_cents,
        "excluded_invalid_internal_cents": excluded_invalid_internal_cents,
        "excluded_dup_cents": excluded_dup_cents,
        "excluded_prepaid_cents": excluded_prepaid_cents,
        "excluded_user_cents": excluded_user_cents,
        "excluded_fixed_large_cents": excluded_fixed_large_cents,
        "refund_and_aa_offset_cents": refund_and_aa_offset_cents,
        "excluded_total_cents": excluded_total_cents,
        "net_expense_cents": net_expense_cents,
        "pending_review_count": pending_review_count,
        "active_subscriptions_count": len(active_subs),
        "active_subscriptions_monthly_cents": sub_monthly_cents,
        "active_subscriptions_annual_cents": sub_annual_cents,
        "waterfall": waterfall,
        "categories": categories,
        "channels": channels,
        "large_expenses": large_expenses,
        "unclassified_merchants": unclassified_merchants,
        "unclassified_total_cents": unclassified_total_cents,
        "unclassified_share_pct": unclassified_share_pct,
        "top_merchants": top_merchants,
        "monthly_trend": _aggregate_monthly_trend(all_txs),
        "budgets": budgets_list,
        "transaction_count": len(txs),
    }


def export_markdown_report(repo: LedgerRepository, month: str = "all") -> str:
    """Render a plain-Chinese Markdown reconciliation and subscription assassin report."""
    ov = compute_overview_data(repo, month=month)
    subs = repo.list_subscriptions()
    period_label = "全部已导入月份" if month == "all" else month

    lines: list[str] = [
        f"# bill-radar 对账月报（{period_label}）",
        "",
        "> 100% 本地离线生成，所有金额已按规则清洗并折算为人民币。",
        "",
        "## 一、真实净花销拆解",
        "",
        "| 项目 | 金额 (CNY) |",
        "| :--- | ---: |",
        f"| 原始账单支出总额 | ¥{ov['raw_expense_cents'] / 100:,.2f} |",
        f"| 减去：还款 / 内部流转 / 失效关闭 | -¥{ov['excluded_invalid_internal_cents'] / 100:,.2f} |",
        f"| 减去：跨渠道绑卡重复记账 | -¥{ov['excluded_dup_cents'] / 100:,.2f} |",
        f"| 减去：全额/部分退款与已确认AA冲正 | -¥{ov['refund_and_aa_offset_cents'] / 100:,.2f} |",
    ]
    if ov["excluded_prepaid_cents"] > 0:
        lines.append(f"| 减去：交通/储值卡预充值 | -¥{ov['excluded_prepaid_cents'] / 100:,.2f} |")
    if ov["excluded_user_cents"] > 0:
        lines.append(f"| 减去：人工标记为非消费 | -¥{ov['excluded_user_cents'] / 100:,.2f} |")
    if ov["excluded_fixed_large_cents"] > 0:
        lines.append(f"| 减去：固定大额支出(房租等) | -¥{ov['excluded_fixed_large_cents'] / 100:,.2f} |")
    lines.extend(
        [
            f"| **真实净花销** | **¥{ov['net_expense_cents'] / 100:,.2f}** |",
            "",
            f"- 待复核提醒：当前共有 **{ov['pending_review_count']}** 条灰色流水待人工确认。",
            "",
            "## 二、消费分类占比",
            "",
            "| 分类 | 笔数 | 净花销 (CNY) | 占比 |",
            "| :--- | ---: | ---: | ---: |",
        ]
    )

    net = ov["net_expense_cents"] or 1
    for cat in ov["categories"]:
        if cat["cents"] == 0:
            continue
        pct = cat["cents"] / net * 100.0
        lines.append(
            f"| {cat['category']} | {cat['count']} 笔 | ¥{cat['cents'] / 100:,.2f} | {pct:.1f}% |"
        )

    lines.extend(
        [
            "",
            "## 三、订阅防刺客雷达清单（按年化成本降序）",
            "",
            "| 订阅项目 | 周期 | 原币均价 | 折合月费 | 预估年化 | 扣款渠道 | 风险/提示 |",
            "| :--- | :--- | ---: | ---: | ---: | :--- | :--- |",
        ]
    )
    for sub in subs:
        if sub["status"] == "ignored":
            continue
        tags: list[str] = []
        if sub["recharged_after_cancel"]:
            tags.append("⚠️已退订复扣")
        if sub["price_hike_pct"] > 0:
            tags.append(f"📈涨价+{sub['price_hike_pct']:.1f}%")
        if sub["charge_count"] == 1:
            tags.append("首月/单月词库预警")
        if sub["status"] == "cancelled":
            tags.append("已标记退订")
        tag_str = " / ".join(tags) or "正常连续扣款"
        lines.append(
            f"| {sub['display_name']} | {sub['billing_cycle']} | "
            f"{sub['orig_currency']} {sub['avg_orig_cents'] / 100:.2f} | "
            f"¥{sub['est_monthly_cny_cents'] / 100:,.2f} | "
            f"¥{sub['est_annual_cny_cents'] / 100:,.2f} | "
            f"{sub['channel_summary']} | {tag_str} |"
        )

    top_large = ov.get("large_expenses", [])[:5]
    if top_large:
        lines.extend(
            [
                "",
                "## 四、大额支出 Top 5",
                "",
                "| 日期 | 商户 | 分类 | 净支出 (CNY) |",
                "| :--- | :--- | :--- | ---: |",
            ]
        )
        for item in top_large:
            title_label = (
                f"{item['display_title']} ({item['platform_tag']})"
                if item.get("platform_tag")
                else item.get("display_title", item["raw_merchant"])
            )
            lines.append(
                f"| {item['tx_time'][:10]} | {title_label} | {item['category']} | ¥{item['effective_cny_cents'] / 100:,.2f} |"
            )

    return "\n".join(lines) + "\n"


def export_cleaned_csv(repo: LedgerRepository, month: str = "all") -> bytes:
    """Export cleaned transactions with audit trail as UTF-8-SIG CSV bytes."""
    txs = repo.list_joined_transactions(month=month)
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(
        [
            "交易时间",
            "渠道",
            "账户",
            "交易方向",
            "商户",
            "标准化商户",
            "消费分类",
            "账务状态",
            "原币种",
            "原币金额",
            "折算人民币基准",
            "净计入人民币",
            "汇率来源",
            "使用汇率",
            "命中规则说明",
        ]
    )
    for tx in txs:
        trace_str = "；".join(
            f"[{step.get('rule_id')}] {step.get('summary')}"
            for step in tx.get("rule_trace", [])
        )
        writer.writerow(
            [
                tx["tx_time"],
                tx["channel"],
                tx["account_label"],
                tx["direction"],
                tx["raw_merchant"],
                tx["norm_merchant"],
                tx["category"],
                _ROLE_LABELS.get(tx["accounting_role"], tx["accounting_role"]),
                tx["orig_currency"],
                f"{int(tx['orig_amount_cents']) / 100:.2f}",
                f"{int(tx['effective_cny_base_cents']) / 100:.2f}",
                f"{int(tx['effective_cny_cents']) / 100:.2f}",
                tx["effective_fx_source"],
                tx["effective_fx_rate"],
                trace_str,
            ]
        )
    return buf.getvalue().encode("utf-8-sig")
