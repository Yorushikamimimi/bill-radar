"""End-to-end FastAPI TestClient verification against isolated temp SQLite database."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fastapi.testclient import TestClient

from bill_radar.main import create_app

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def test_full_api_workflow_e2e(tmp_path: Path) -> None:
    golden = json.loads((FIXTURES / "golden_truth.json").read_text(encoding="utf-8"))
    app = create_app(db_path=tmp_path / "e2e.db")

    with TestClient(app, base_url="http://127.0.0.1") as client:
        # 1. Health check
        r_health = client.get("/api/health")
        assert r_health.status_code == 200
        assert r_health.json()["mode"] == "offline-local-only"

        # 2. Upload encrypted zip WITHOUT password first -> triggers needs_password cleanly
        zip_bytes = (FIXTURES / "wechat_protected_2026_10.zip").read_bytes()
        r_zip_need = client.post(
            "/api/imports",
            files=[("files", ("wechat_protected_2026_10.zip", zip_bytes, "application/zip"))],
        )
        assert r_zip_need.status_code == 200
        body_need = r_zip_need.json()
        assert len(body_need["needs_password"]) == 1
        assert body_need["needs_password"][0]["reason"] == "missing"

        # 3. Upload all 5 fixtures WITH zip password
        upload_files = [
            ("files", (fname, (FIXTURES / fname).read_bytes(), "application/octet-stream"))
            for fname in golden["files"]
        ]
        r_imp = client.post(
            "/api/imports",
            files=upload_files,
            data={"zip_passwords": json.dumps({"wechat_protected_2026_10.zip": golden["zip_password"]})},
        )
        assert r_imp.status_code == 200
        imp_data = r_imp.json()
        assert not imp_data["needs_password"]
        assert not imp_data["errors"]
        assert imp_data["recompute"]["total_transactions"] == golden["counts"]["unique_raw_transactions"]

        # 4. Months & Overview golden truth check + waterfall arithmetic invariant
        r_months = client.get("/api/months")
        assert r_months.status_code == 200
        assert set(r_months.json()) == {"2026-08", "2026-09", "2026-10"}

        for m, expected_cents in [
            ("2026-08", golden["monthly_net_expense_cents"]["initial"]["2026-08"]),
            ("2026-09", golden["monthly_net_expense_cents"]["initial"]["2026-09"]),
            ("2026-10", golden["monthly_net_expense_cents"]["initial"]["2026-10"]),
            ("all", golden["monthly_net_expense_cents"]["initial"]["total"]),
        ]:
            ov = client.get(f"/api/overview?month={m}").json()
            assert ov["net_expense_cents"] == expected_cents
            assert ov["raw_expense_cents"] - ov["excluded_total_cents"] == ov["net_expense_cents"]

        # 5. Reviews flow: confirm AA and promo-diff dup
        reviews = client.get("/api/reviews").json()
        assert len(reviews["pending"]) == golden["counts"]["initial_pending_review_count"]

        for item in reviews["pending"]:
            dec = client.post(
                "/api/reviews/decide",
                json={"link_key": item["link_key"], "decision": "confirm"},
            )
            assert dec.status_code == 200

        ov_after_reviews = client.get("/api/overview?month=2026-10").json()
        assert ov_after_reviews["net_expense_cents"] == golden["monthly_net_expense_cents"]["after_confirm_aa_and_promo_dup"]["2026-10"]
        assert ov_after_reviews["pending_review_count"] == 0

        # 6. Toggle prepaid transit off
        r_prepaid = client.post(
            "/api/settings/prepaid-transit",
            json={"exclude_prepaid_transit": True},
        )
        assert r_prepaid.status_code == 200
        ov_after_prepaid = client.get("/api/overview?month=2026-10").json()
        assert ov_after_prepaid["net_expense_cents"] == golden["monthly_net_expense_cents"]["after_confirm_all_and_exclude_prepaid_transit"]["2026-10"]

        # 7. Subscriptions & status toggle
        subs = client.get("/api/subscriptions").json()
        assert len(subs) == golden["expected_subscriptions"]["count"]
        first_id = subs[0]["id"]
        first_key = subs[0]["sub_key"]
        r_sub_status = client.post(
            f"/api/subscriptions/{first_id}/status",
            json={"status": "cancelled"},
        )
        assert r_sub_status.status_code == 200
        subs_updated = client.get("/api/subscriptions").json()
        target = [s for s in subs_updated if s["sub_key"] == first_key][0]
        assert target["status"] == "cancelled"
        assert target["recharged_after_cancel"] is False

        # 8. Manual FX override updates USD calculations
        r_fx = client.post(
            "/api/fx-rates",
            json={"currency": "USD", "month": "2026-10", "rate": "8.00"},
        )
        assert r_fx.status_code == 200
        fx_info = client.get("/api/fx-rates").json()
        assert fx_info["manual_overrides"]["USD:2026-10"] == "8.00"

        # 9. Transactions audit trace & search
        txs = client.get("/api/transactions?month=2026-10&q=优衣库").json()
        assert len(txs) == 2
        assert any(t["accounting_role"] == "excluded_refunded" and t["rule_trace"] for t in txs)

        # 10. Export Markdown & CSV
        r_md = client.get("/api/export/markdown?month=2026-10")
        assert r_md.status_code == 200
        assert "bill-radar 对账月报（2026-10）" in r_md.text
        assert "真实净花销" in r_md.text

        r_csv = client.get("/api/export/csv?month=2026-10")
        assert r_csv.status_code == 200
        assert r_csv.content.startswith(b"\xef\xbb\xbf")
        assert "命中规则说明" in r_csv.content.decode("utf-8-sig")

        # 11. Custom CSV column mapping + saved template lifecycle
        custom_csv = b"TxTime,Merchant,Amt\n2026-10-22,Custom Bookshop,45.00\n"
        r_unk = client.post(
            "/api/imports",
            files=[("files", ("custom.csv", custom_csv, "text/csv"))],
        ).json()
        assert len(r_unk["needs_csv_mapping"]) == 1
        assert r_unk["needs_csv_mapping"][0]["headers"] == ["TxTime", "Merchant", "Amt"]

        mapping = {
            "date_col": "TxTime",
            "merchant_col": "Merchant",
            "amount_col": "Amt",
            "default_currency": "CNY",
            "account_label": "自定义测试卡",
        }
        r_mapped = client.post(
            "/api/imports",
            files=[("files", ("custom.csv", custom_csv, "text/csv"))],
            data={
                "csv_mapping": json.dumps(mapping),
                "save_template_name": "测试银行模板",
            },
        ).json()
        assert r_mapped["imported"][0]["inserted_count"] == 1
        tpls = client.get("/api/csv-templates").json()
        assert len(tpls) == 1
        assert client.delete(f"/api/csv-templates/{tpls[0]['id']}").json()["deleted"] is True

        # 12. Reset + Demo loader
        assert client.post("/api/ledger/reset").json()["status"] == "reset"
        assert client.get("/api/overview?month=all").json()["transaction_count"] == 0
        r_demo = client.post("/api/demo/load-fixtures")
        assert r_demo.status_code == 200
        assert client.get("/api/overview?month=all").json()["net_expense_cents"] == golden["monthly_net_expense_cents"]["initial"]["total"]


def test_serves_built_frontend_with_strict_csp(tmp_path: Path) -> None:
    from bill_radar.config import FRONTEND_DIST_DIR

    if not (FRONTEND_DIST_DIR / "index.html").exists():
        pytest.skip("frontend/dist 未构建，先运行 pnpm --dir frontend build")
    app = create_app(db_path=tmp_path / "ui.db")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        r_root = client.get("/")
        assert r_root.status_code == 200
        assert "bill-radar" in r_root.text
        csp = r_root.headers.get("content-security-policy", "")
        assert "default-src 'self'" in csp
        assert "connect-src 'self'" in csp


def test_find_available_port_skips_occupied_port() -> None:
    import socket
    from bill_radar.main import _find_available_port

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    occupied_port = sock.getsockname()[1]
    try:
        chosen = _find_available_port(occupied_port, max_tries=20)
        assert chosen > occupied_port
    finally:
        sock.close()

