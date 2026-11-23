"""Golden truth and R1-R7 reconciliation engine verification tests."""

from __future__ import annotations

import json
from pathlib import Path

from bill_radar.db.repository import LedgerRepository
from bill_radar.engine.pipeline import recompute_ledger
from bill_radar.parsers.base import parse_file_bytes

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _ingest_all_fixtures(repo: LedgerRepository, golden: dict) -> None:
    for fname in golden["files"]:
        content = (FIXTURES / fname).read_bytes()
        for res in parse_file_bytes(
            file_name=fname,
            content=content,
            zip_passwords={fname: golden["zip_password"]},
        ):
            repo.insert_batch_and_transactions(
                file_name=res.file_name,
                file_sha256=res.file_sha256,
                channel=res.channel,
                transactions=res.transactions,
            )


def _sum_net_expense_by_month(repo: LedgerRepository) -> dict[str, int]:
    txs = repo.list_joined_transactions()
    totals: dict[str, int] = {"2026-08": 0, "2026-09": 0, "2026-10": 0, "total": 0}
    for tx in txs:
        if tx["accounting_role"] in ("net_expense", "prepaid_transit"):
            amt = int(tx["effective_cny_cents"])
            m = tx["tx_time"][:7]
            totals[m] = totals.get(m, 0) + amt
            totals["total"] += amt
    return totals


def test_reconcile_engine_matches_golden_truth_to_exact_cent(tmp_path: Path) -> None:
    golden = json.loads((FIXTURES / "golden_truth.json").read_text(encoding="utf-8"))
    repo = LedgerRepository(tmp_path / "reconcile.db")
    try:
        _ingest_all_fixtures(repo, golden)
        summary = recompute_ledger(repo)

        assert summary["total_transactions"] == golden["counts"]["unique_raw_transactions"]
        assert summary["pending_review_count"] == golden["counts"]["initial_pending_review_count"]

        joined = repo.list_joined_transactions()
        links = repo.list_reconcile_links()

        # Verify R1, R2, R3, R4 counts
        excluded_invalid = [t for t in joined if t["accounting_role"] == "excluded_invalid"]
        excluded_internal = [t for t in joined if t["accounting_role"] == "excluded_internal"]
        excluded_dup = [t for t in joined if t["accounting_role"] == "excluded_dup"]
        assert len(excluded_invalid) == golden["counts"]["excluded_invalid_count"]
        assert len(excluded_internal) == golden["counts"]["excluded_internal_count"]
        assert len(excluded_dup) == golden["counts"]["auto_cross_channel_dup_count"]
        assert sum(t["effective_cny_base_cents"] for t in excluded_dup) == golden["counts"]["auto_cross_channel_dup_cents"]

        # Verify R4 anti-double-refund: Uniqlo = 0, JD = 12000, Taobao = 10000
        by_merchant = {t["raw_merchant"]: t for t in joined if t["direction"] == "expense"}
        assert by_merchant["优衣库"]["effective_cny_cents"] == 0
        assert by_merchant["优衣库"]["accounting_role"] == "excluded_refunded"
        assert any("防双重冲减" in step["summary"] for step in by_merchant["优衣库"]["rule_trace"])
        assert by_merchant["京东自营"]["effective_cny_cents"] == 12000
        assert by_merchant["淘宝-极客配件店"]["effective_cny_cents"] == 10000

        # Verify R5 prepaid transit tag
        assert by_merchant["Apple Pay交通卡"]["accounting_role"] == "prepaid_transit"
        assert by_merchant["Apple Pay交通卡"]["effective_cny_cents"] == 10000

        # Verify initial monthly & total net expense down to exact cent
        initial_totals = _sum_net_expense_by_month(repo)
        assert initial_totals == golden["monthly_net_expense_cents"]["initial"]

        # Confirm R6 AA pending review item -> Oct drops by 15000
        aa_links = [l for l in links if l["link_type"] == "aa_offset"]
        assert len(aa_links) == 1
        repo.upsert_override(
            target_type="link",
            target_key=aa_links[0]["link_key"],
            decision="confirm",
        )
        recompute_ledger(repo)
        after_aa = _sum_net_expense_by_month(repo)
        assert after_aa["2026-10"] == golden["monthly_net_expense_cents"]["after_confirm_aa"]["2026-10"]
        assert after_aa["total"] == golden["monthly_net_expense_cents"]["after_confirm_aa"]["total"]

        # Confirm R3 gray promo-diff duplicate -> Oct drops by 21650
        gray_dup_links = [
            l for l in links if l["link_type"] == "cross_channel_dup" and l["confidence"] == "medium"
        ]
        assert len(gray_dup_links) == 1
        repo.upsert_override(
            target_type="link",
            target_key=gray_dup_links[0]["link_key"],
            decision="confirm",
        )
        recompute_ledger(repo)
        after_promo = _sum_net_expense_by_month(repo)
        assert after_promo["2026-10"] == golden["monthly_net_expense_cents"]["after_confirm_aa_and_promo_dup"]["2026-10"]
        assert after_promo["total"] == golden["monthly_net_expense_cents"]["after_confirm_aa_and_promo_dup"]["total"]

        # Toggle exclude_prepaid_transit = True -> Oct drops by 10000
        repo.upsert_override(
            target_type="setting",
            target_key="exclude_prepaid_transit",
            decision="on",
        )
        recompute_ledger(repo)
        after_transit = _sum_net_expense_by_month(repo)
        assert after_transit["2026-10"] == golden["monthly_net_expense_cents"]["after_confirm_all_and_exclude_prepaid_transit"]["2026-10"]
        assert after_transit["total"] == golden["monthly_net_expense_cents"]["after_confirm_all_and_exclude_prepaid_transit"]["total"]
    finally:
        repo.close()


def test_r3_strict_one_to_one_locking_does_not_over_deduct(tmp_path: Path) -> None:
    """Two identical-amount WeChat coffees on same day with only 1 bank charge must keep 1 coffee."""
    repo = LedgerRepository(tmp_path / "lock.db")
    try:
        wechat_csv = "\n".join(
            [
                "微信支付账单明细",
                "交易时间,交易类型,交易对方,商品,收/支,金额(元),支付方式,当前状态,交易单号,商户单号,备注",
                "2026-10-05 09:00:00,商户消费,瑞幸咖啡,拿铁,支出,¥30.00,招商银行信用卡(4321),支付成功,W1,M1,/",
                "2026-10-05 14:00:00,商户消费,瑞幸咖啡,美式,支出,¥30.00,招商银行信用卡(4321),支付成功,W2,M2,/",
            ]
        ).encode("utf-8-sig")
        cmb_csv = "\n".join(
            [
                "交易日,记账日,交易摘要,卡号末四位,交易币种,交易金额,记账币种,记账金额",
                "2026-10-05,2026-10-06,财付通-瑞幸咖啡,4321,CNY,30.00,CNY,30.00",
            ]
        ).encode("utf-8")

        for fname, data in [("w.csv", wechat_csv), ("c.csv", cmb_csv)]:
            res = parse_file_bytes(file_name=fname, content=data)[0]
            repo.insert_batch_and_transactions(
                file_name=fname,
                file_sha256=res.file_sha256,
                channel=res.channel,
                transactions=res.transactions,
            )

        recompute_ledger(repo)
        joined = repo.list_joined_transactions()
        net_sum = sum(t["effective_cny_cents"] for t in joined if t["accounting_role"] == "net_expense")
        assert net_sum == 6000  # Both coffees remain counted; only the 1 duplicate bank row is excluded
        assert len([t for t in joined if t["accounting_role"] == "excluded_dup"]) == 1
    finally:
        repo.close()
