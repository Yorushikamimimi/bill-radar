"""Subscription assassin radar verification tests."""

from __future__ import annotations

import json
from pathlib import Path

from bill_radar.db.repository import LedgerRepository
from bill_radar.engine.pipeline import recompute_ledger
from bill_radar.parsers.base import parse_file_bytes

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _ingest_all(repo: LedgerRepository, golden: dict) -> None:
    for fname in golden["files"]:
        for res in parse_file_bytes(
            file_name=fname,
            content=(FIXTURES / fname).read_bytes(),
            zip_passwords={fname: golden["zip_password"]},
        ):
            repo.insert_batch_and_transactions(
                file_name=res.file_name,
                file_sha256=res.file_sha256,
                channel=res.channel,
                transactions=res.transactions,
            )


def test_subscription_radar_detects_all_8_expected_items(tmp_path: Path) -> None:
    golden = json.loads((FIXTURES / "golden_truth.json").read_text(encoding="utf-8"))
    repo = LedgerRepository(tmp_path / "subs.db")
    try:
        _ingest_all(repo, golden)
        recompute_ledger(repo)
        subs = repo.list_subscriptions()

        assert len(subs) == golden["expected_subscriptions"]["count"]

        for req in golden["expected_subscriptions"]["required_items"]:
            needle = req["norm_merchant_contains"].upper()
            matches = [
                s
                for s in subs
                if needle in s["norm_merchant"].upper() or needle in s["display_name"].upper()
            ]
            assert matches, f"Missing expected subscription: {needle}"
            sub = matches[0]
            assert sub["charge_count"] == req["charge_count"]
            if "billing_cycle" in req:
                assert sub["billing_cycle"] == req["billing_cycle"]
            if "detection_source" in req:
                assert sub["detection_source"] == req["detection_source"]
            if "min_price_hike_pct" in req:
                assert sub["price_hike_pct"] >= req["min_price_hike_pct"]

        # Verify sorting descending by annualized cost
        annuals = [s["est_annual_cny_cents"] for s in subs]
        assert annuals == sorted(annuals, reverse=True)
    finally:
        repo.close()


def test_recharged_after_cancel_red_alert(tmp_path: Path) -> None:
    repo = LedgerRepository(tmp_path / "cancel_alert.db")
    try:
        csv_aug_sep = "\n".join(
            [
                "Transaction Date,Post Date,Description,Currency,Amount",
                "2026-08-05,2026-08-06,NOTION LABS INC,USD,10.00",
                "2026-09-05,2026-09-06,NOTION LABS INC,USD,10.00",
            ]
        ).encode("utf-8")
        res1 = parse_file_bytes(file_name="sub1.csv", content=csv_aug_sep)[0]
        repo.insert_batch_and_transactions(
            file_name="sub1.csv",
            file_sha256=res1.file_sha256,
            channel=res1.channel,
            transactions=res1.transactions,
        )
        recompute_ledger(repo)
        subs = repo.list_subscriptions()
        assert len(subs) == 1

        # Mark as cancelled in September before October charge arrives
        repo.upsert_override(
            target_type="subscription",
            target_key=f"sub:{subs[0]['sub_key']}",
            decision="cancelled",
            payload={"cancelled_after_date": "2026-09-20"},
        )

        csv_oct = "\n".join(
            [
                "Transaction Date,Post Date,Description,Currency,Amount",
                "2026-10-05,2026-10-06,NOTION LABS INC,USD,10.00",
            ]
        ).encode("utf-8")
        res2 = parse_file_bytes(file_name="sub2.csv", content=csv_oct)[0]
        repo.insert_batch_and_transactions(
            file_name="sub2.csv",
            file_sha256=res2.file_sha256,
            channel=res2.channel,
            transactions=res2.transactions,
        )
        recompute_ledger(repo)
        subs_after = repo.list_subscriptions()
        assert subs_after[0]["status"] == "cancelled"
        assert subs_after[0]["recharged_after_cancel"] is True
    finally:
        repo.close()
