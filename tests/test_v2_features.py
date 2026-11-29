"""Tests for bill-radar v2.0 features: 12 categories, merchant memory, flags, budgets, drill-down, and ~/Downloads scanner."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from bill_radar.db.repository import LedgerRepository
from bill_radar.main import create_app
from bill_radar.parsers.base import parse_file_bytes

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _make_wechat_csv(rows: list[tuple[str, str, str, str, str, str]]) -> bytes:
    """Build synthetic WeChat CSV bytes: (tx_time, tx_type, merchant, product, amount, tx_id)."""
    lines = [
        "微信支付账单明细",
        "交易时间,交易类型,交易对方,商品,收/支,金额(元),支付方式,当前状态,交易单号,商户单号,备注",
    ]
    for tx_time, tx_type, merchant, product, amount, tx_id in rows:
        lines.append(
            f"{tx_time},{tx_type},{merchant},{product},支出,¥{amount},零钱,支付成功,{tx_id},M_{tx_id},/"
        )
    return "\n".join(lines).encode("utf-8-sig")


def test_v2_12_category_classification_coverage(tmp_path: Path) -> None:
    csv_bytes = _make_wechat_csv(
        [
            ("2026-10-01 12:00:00", "商户消费", "公司员工食堂A区", "午餐", "18.00", "V2_01"),
            ("2026-10-02 09:00:00", "商户消费", "瑞幸咖啡", "拿铁", "19.00", "V2_02"),
            ("2026-10-03 18:30:00", "商户消费", "美团外卖", "黄焖鸡", "32.00", "V2_03"),
            ("2026-10-04 08:20:00", "商户消费", "滴滴出行", "快车", "26.00", "V2_04"),
            ("2026-10-05 10:00:00", "商户消费", "OPENAI *CHATGPT", "Plus", "140.00", "V2_05"),
            ("2026-10-06 20:00:00", "商户消费", "哔哩哔哩大会员", "月卡", "25.00", "V2_06"),
            ("2026-10-07 15:00:00", "商户消费", "老百姓大药房", "感冒药", "45.00", "V2_07"),
            ("2026-10-08 16:00:00", "商户消费", "优衣库", "外套", "199.00", "V2_08"),
            ("2026-10-09 11:00:00", "商户消费", "自如房屋租赁", "十月房租", "3500.00", "V2_09"),
            ("2026-10-10 21:00:00", "商户消费", "拼多多平台商户", "抽纸", "29.90", "V2_10"),
            ("2026-10-11 19:00:00", "微信红包", "微信红包-群红包", "中秋祝福", "100.00", "V2_11"),
            ("2026-10-12 13:00:00", "商户消费", "巷口无名小摊", "小物件", "12.00", "V2_12"),
        ]
    )

    app = create_app(db_path=tmp_path / "cats.db")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        cats_resp = client.get("/api/categories").json()
        assert len(cats_resp["categories"]) == 12
        assert cats_resp["fallback"] == "其他消费"

        imp = client.post(
            "/api/imports",
            files=[("files", ("wechat_cats.csv", csv_bytes, "text/csv"))],
        )
        assert imp.status_code == 200
        txs = client.get("/api/transactions").json()
        by_ext = {t["external_tx_id"]: t["category"] for t in txs}

        assert by_ext["V2_01"] == "食堂与团餐"
        assert by_ext["V2_02"] == "咖啡茶饮"
        assert by_ext["V2_03"] == "餐饮与外卖"
        assert by_ext["V2_04"] == "交通出行"
        assert by_ext["V2_05"] == "AI与软件订阅"
        assert by_ext["V2_06"] == "影音与会员"
        assert by_ext["V2_07"] == "医疗健康"
        assert by_ext["V2_08"] == "服饰美妆"
        assert by_ext["V2_09"] == "住房水电物业"
        assert by_ext["V2_10"] == "网购与商超日用"
        assert by_ext["V2_11"] == "人情转账与红包"
        assert by_ext["V2_12"] == "其他消费"


def test_merchant_memory_rule_and_tx_override_precedence(tmp_path: Path) -> None:
    csv_bytes = _make_wechat_csv(
        [
            ("2026-10-01 12:00:00", "商户消费", "楼下张记面粉摊", "午饭", "16.00", "MR_1"),
            ("2026-10-02 12:15:00", "商户消费", "楼下张记面粉摊", "加蛋", "18.00", "MR_2"),
            ("2026-10-03 18:00:00", "商户消费", "李记小馆", "晚饭", "50.00", "MR_3"),
        ]
    )

    app = create_app(db_path=tmp_path / "memory.db")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        client.post(
            "/api/imports",
            files=[("files", ("wechat_mem.csv", csv_bytes, "text/csv"))],
        )

        # Remember merchant "楼下张记面粉摊" -> "餐饮与外卖"
        r_mem = client.post(
            "/api/merchants/classify",
            json={"norm_merchant": "楼下张记面粉摊", "category": "餐饮与外卖"},
        )
        assert r_mem.status_code == 200

        txs = {t["external_tx_id"]: t for t in client.get("/api/transactions").json()}
        assert txs["MR_1"]["category"] == "餐饮与外卖"
        assert txs["MR_1"]["category_source"] == "merchant_rule"
        assert txs["MR_2"]["category"] == "餐饮与外卖"
        assert txs["MR_2"]["category_source"] == "merchant_rule"

        # Single tx override beats merchant rule
        r_single = client.post(
            f"/api/transactions/{txs['MR_1']['id']}/classify",
            json={"category": "食堂与团餐", "remember_merchant": False},
        )
        assert r_single.status_code == 200
        txs2 = {t["external_tx_id"]: t for t in client.get("/api/transactions").json()}
        assert txs2["MR_1"]["category"] == "食堂与团餐"
        assert txs2["MR_1"]["category_source"] == "tx_override"
        assert txs2["MR_2"]["category"] == "餐饮与外卖"
        assert txs2["MR_2"]["category_source"] == "merchant_rule"

        # Resetting ledger must keep persistent merchant_category_rules
        rules = client.get("/api/merchant-rules").json()
        assert len(rules) == 1
        rule_id = rules[0]["id"]
        assert client.post("/api/ledger/reset").status_code == 200
        assert len(client.get("/api/merchant-rules").json()) == 1

        # Re-importing applies remembered rule automatically
        client.post(
            "/api/imports",
            files=[("files", ("wechat_mem.csv", csv_bytes, "text/csv"))],
        )
        txs3 = {t["external_tx_id"]: t for t in client.get("/api/transactions").json()}
        assert txs3["MR_1"]["category"] == "餐饮与外卖"

        # Deleting rule reverts back to deterministic rule ("其他消费")
        assert client.delete(f"/api/merchant-rules/{rule_id}").json()["deleted"] is True
        txs4 = {t["external_tx_id"]: t for t in client.get("/api/transactions").json()}
        assert txs4["MR_1"]["category"] == "其他消费"


def test_non_expense_and_fixed_large_flags_and_waterfall_invariant(tmp_path: Path) -> None:
    csv_bytes = _make_wechat_csv(
        [
            ("2026-10-01 10:00:00", "转账", "老王-转回借款", "往来款", "2000.00", "FL_1"),
            ("2026-10-02 10:00:00", "商户消费", "自如房租", "十月租金", "4500.00", "FL_2"),
            ("2026-10-03 12:00:00", "商户消费", "美团外卖", "午饭", "40.00", "FL_3"),
        ]
    )

    app = create_app(db_path=tmp_path / "flags.db")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        client.post(
            "/api/imports",
            files=[("files", ("wechat_flags.csv", csv_bytes, "text/csv"))],
        )
        ov0 = client.get("/api/overview?month=all").json()
        assert ov0["net_expense_cents"] == 654000
        assert ov0["raw_expense_cents"] - ov0["excluded_total_cents"] == ov0["net_expense_cents"]

        txs = {t["external_tx_id"]: t for t in client.get("/api/transactions").json()}

        # Mark FL_1 as non_expense
        assert client.post(
            f"/api/transactions/{txs['FL_1']['id']}/flag",
            json={"flag": "non_expense"},
        ).status_code == 200
        ov1 = client.get("/api/overview?month=all").json()
        assert ov1["excluded_user_cents"] == 200000
        assert ov1["net_expense_cents"] == 454000
        assert ov1["raw_expense_cents"] - ov1["excluded_total_cents"] == ov1["net_expense_cents"]
        assert all(item["id"] != txs["FL_1"]["id"] for item in ov1["large_expenses"])

        # Mark FL_2 as fixed_large (initially included in net spend)
        assert client.post(
            f"/api/transactions/{txs['FL_2']['id']}/flag",
            json={"flag": "fixed_large"},
        ).status_code == 200
        ov2 = client.get("/api/overview?month=all").json()
        assert ov2["fixed_large_count"] == 1
        assert ov2["net_expense_cents"] == 454000

        # Exclude fixed_large -> hides ¥4,500 rent cleanly from net spend while preserving invariant
        assert client.post(
            "/api/settings/fixed-large",
            json={"exclude_fixed_large": True},
        ).status_code == 200
        ov3 = client.get("/api/overview?month=all").json()
        assert ov3["excluded_fixed_large_cents"] == 450000
        assert ov3["net_expense_cents"] == 4000
        assert ov3["raw_expense_cents"] - ov3["excluded_total_cents"] == ov3["net_expense_cents"]
        rent_entry = [x for x in ov3["large_expenses"] if x["id"] == txs["FL_2"]["id"]][0]
        assert rent_entry["is_excluded_by_toggle"] is True

        # Restore FL_1 to normal
        assert client.post(
            f"/api/transactions/{txs['FL_1']['id']}/flag",
            json={"flag": "normal"},
        ).status_code == 200
        ov4 = client.get("/api/overview?month=all").json()
        assert ov4["excluded_user_cents"] == 0
        assert ov4["net_expense_cents"] == 204000


def test_category_budgets_crud_and_overview_usage(tmp_path: Path) -> None:
    csv_bytes = _make_wechat_csv(
        [
            ("2026-09-10 09:00:00", "商户消费", "瑞幸咖啡", "拿铁", "120.00", "BG_1"),
            ("2026-10-10 09:00:00", "商户消费", "星巴克", "美式", "180.00", "BG_2"),
        ]
    )

    app = create_app(db_path=tmp_path / "budgets.db")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        client.post(
            "/api/imports",
            files=[("files", ("wechat_budgets.csv", csv_bytes, "text/csv"))],
        )
        assert client.post(
            "/api/budgets",
            json={"category": "咖啡茶饮", "monthly_limit_cents": 10000},
        ).status_code == 200

        ov_all = client.get("/api/overview?month=all").json()
        coffee_all = [c for c in ov_all["categories"] if c["category"] == "咖啡茶饮"][0]
        assert coffee_all["monthly_avg_cents"] == 15000
        assert coffee_all["budget_cents"] == 10000
        assert coffee_all["budget_used_pct"] == 150.0

        ov_sep = client.get("/api/overview?month=2026-09").json()
        coffee_sep = [c for c in ov_sep["categories"] if c["category"] == "咖啡茶饮"][0]
        assert coffee_sep["monthly_avg_cents"] == 12000
        assert coffee_sep["budget_used_pct"] == 120.0

        # Budgets survive ledger reset and can be deleted
        assert client.post("/api/ledger/reset").status_code == 200
        assert len(client.get("/api/budgets").json()) == 1
        assert client.delete("/api/budgets/咖啡茶饮").json()["deleted"] is True
        assert len(client.get("/api/budgets").json()) == 0


def test_downloads_scanner_security_and_encrypted_zip_import(tmp_path: Path) -> None:
    golden = json.loads((FIXTURES / "golden_truth.json").read_text(encoding="utf-8"))
    downloads_dir = tmp_path / "downloads"
    downloads_dir.mkdir()
    outside_secret = tmp_path / "secret.csv"
    outside_secret.write_text("a,b,c\n1,2,3\n", encoding="utf-8")

    zip_name = "wechat_protected_2026_10.zip"
    shutil.copy2(FIXTURES / zip_name, downloads_dir / zip_name)
    (downloads_dir / "vacation_notes.txt").write_text("not a bill", encoding="utf-8")
    (downloads_dir / "random_table.csv").write_text("x,y\n1,2\n", encoding="utf-8")
    (downloads_dir / "subdir").mkdir()
    (downloads_dir / "subdir" / "账单.csv").write_text("x,y\n1,2\n", encoding="utf-8")

    app = create_app(db_path=tmp_path / "dl.db", downloads_dir=downloads_dir)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        scan_default = client.get("/api/downloads/scan?show_all=false").json()
        names_default = [f["file_name"] for f in scan_default["files"]]
        assert names_default == [zip_name]
        assert scan_default["files"][0]["is_encrypted_zip"] is True
        assert scan_default["files"][0]["likely_channel"] == "wechat"

        scan_all = client.get("/api/downloads/scan?show_all=true").json()
        names_all = {f["file_name"] for f in scan_all["files"]}
        assert names_all == {zip_name, "random_table.csv"}

        # Reject path traversal and subdirectory reads with HTTP 400
        for bad_name in ("../secret.csv", "subdir/账单.csv", "/etc/passwd"):
            r_bad = client.post(
                "/api/imports/from-downloads",
                json={"file_names": [bad_name], "zip_passwords": {}},
            )
            assert r_bad.status_code == 400

        # Encrypted ZIP without password triggers needs_password
        r_need = client.post(
            "/api/imports/from-downloads",
            json={"file_names": [zip_name], "zip_passwords": {}},
        ).json()
        assert len(r_need["needs_password"]) == 1
        assert r_need["needs_password"][0]["reason"] == "missing"

        # Encrypted ZIP with correct password imports cleanly
        r_ok = client.post(
            "/api/imports/from-downloads",
            json={
                "file_names": [zip_name],
                "zip_passwords": {zip_name: golden["zip_password"]},
            },
        ).json()
        assert not r_ok["needs_password"]
        assert r_ok["imported"][0]["inserted_count"] > 0


def test_startup_auto_recomputes_existing_ledger(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_v1.db"
    csv_bytes = _make_wechat_csv(
        [
            ("2026-10-03 18:30:00", "商户消费", "美团外卖", "黄焖鸡", "32.00", "UPG_1"),
        ]
    )
    repo = LedgerRepository(db_path)
    try:
        res = parse_file_bytes(file_name="w.csv", content=csv_bytes)[0]
        repo.insert_batch_and_transactions(
            file_name=res.file_name,
            file_sha256=res.file_sha256,
            channel=res.channel,
            transactions=res.transactions,
        )
        raw_id = repo.list_raw_transactions()[0]["id"]
        # Simulate an older v1.0 derived category in tx_effective_state before v2.0 startup
        with repo.conn:
            repo.conn.execute(
                """
                INSERT INTO tx_effective_state (
                    tx_id, accounting_role, effective_cny_cents, category,
                    is_pending_review, effective_fx_rate, effective_fx_source,
                    effective_cny_base_cents, rule_trace_json
                ) VALUES (?, 'net_expense', 3200, '餐饮美食', 0, '1.0', 'native', 3200, '[]')
                """,
                (raw_id,),
            )
    finally:
        repo.close()

    app = create_app(db_path=db_path)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        txs = client.get("/api/transactions").json()
        assert len(txs) == 1
        assert txs[0]["category"] == "餐饮与外卖"
        assert txs[0]["category_source"] == "rule"
        assert txs[0]["user_flag"] == ""


def test_custom_categories_crud_persistence_and_delete_cascade(tmp_path: Path) -> None:
    csv_bytes = _make_wechat_csv(
        [
            ("2026-10-05 14:00:00", "商户消费", "星海职业技能中心", "秋季课程费用", "1200.00", "CC_1"),
            ("2026-10-06 10:00:00", "商户消费", "晨曦书屋合作社", "教材资料费", "180.00", "CC_2"),
        ]
    )

    app = create_app(db_path=tmp_path / "custom_cats.db")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        # Reject duplicate built-in category
        r_builtin = client.post("/api/categories", json={"name": "餐饮与外卖"})
        assert r_builtin.status_code == 400

        # Create custom category
        r_create = client.post("/api/categories", json={"name": "学费与教育"})
        assert r_create.status_code == 200
        create_data = r_create.json()
        assert "学费与教育" in create_data["categories"]
        assert create_data["custom_categories"] == ["学费与教育"]
        assert create_data["categories"][-1] == "其他消费"

        # Import bills and apply custom category to tx override, merchant rule, and budget
        assert client.post(
            "/api/imports",
            files=[("files", ("wechat_custom.csv", csv_bytes, "text/csv"))],
        ).status_code == 200

        txs = {t["external_tx_id"]: t for t in client.get("/api/transactions").json()}
        assert client.post(
            f"/api/transactions/{txs['CC_1']['id']}/classify",
            json={"category": "学费与教育", "remember_merchant": False},
        ).status_code == 200
        assert client.post(
            "/api/merchants/classify",
            json={"norm_merchant": "晨曦书屋合作社", "category": "学费与教育"},
        ).status_code == 200
        assert client.post(
            "/api/budgets",
            json={"category": "学费与教育", "monthly_limit_cents": 200000},
        ).status_code == 200

        ov = client.get("/api/overview?month=all").json()
        custom_summary = [c for c in ov["categories"] if c["category"] == "学费与教育"]
        assert len(custom_summary) == 1
        assert custom_summary[0]["cents"] == 138000
        assert custom_summary[0]["budget_cents"] == 200000

        # Ledger reset must preserve custom categories
        assert client.post("/api/ledger/reset").status_code == 200
        cats_after_reset = client.get("/api/categories").json()
        assert cats_after_reset["custom_categories"] == ["学费与教育"]

        # Re-import hits persisted custom merchant rule automatically
        assert client.post(
            "/api/imports",
            files=[("files", ("wechat_custom.csv", csv_bytes, "text/csv"))],
        ).status_code == 200
        txs_re = {t["external_tx_id"]: t for t in client.get("/api/transactions").json()}
        assert txs_re["CC_2"]["category"] == "学费与教育"
        assert txs_re["CC_2"]["category_source"] == "merchant_rule"

        # Built-in category cannot be deleted
        assert client.delete("/api/categories/餐饮与外卖").status_code == 400

        # Deleting custom category cascades cleanup & reverts transactions to rule fallback
        r_del = client.delete("/api/categories/学费与教育")
        assert r_del.status_code == 200
        assert r_del.json()["deleted"] is True
        assert client.get("/api/categories").json()["custom_categories"] == []
        assert client.get("/api/budgets").json() == []
        assert client.get("/api/merchant-rules").json() == []

        txs_after_del = {t["external_tx_id"]: t for t in client.get("/api/transactions").json()}
        assert txs_after_del["CC_1"]["category"] == "其他消费"
        assert txs_after_del["CC_2"]["category"] == "其他消费"
        assert txs_after_del["CC_2"]["category_source"] == "rule"


def test_aggregator_display_cleaning_and_sub_merchant_memory(tmp_path: Path) -> None:
    csv_bytes = _make_wechat_csv(
        [
            (
                "2026-10-01 18:20:00",
                "商户消费",
                "美团",
                "合成老火锅（总店）-美团买单-美团App-2601010000111122223333",
                "168.00",
                "AGG_1",
            ),
            (
                "2026-10-02 15:10:00",
                "商户消费",
                "美团",
                "合成鲜果茶-美团App-2601020000444455556666",
                "26.00",
                "AGG_2",
            ),
            (
                "2026-10-03 11:30:00",
                "商户消费",
                "美团",
                "合成数码小件-美团App-2601030000777788889999",
                "58.00",
                "AGG_3",
            ),
            (
                "2026-10-08 19:00:00",
                "商户消费",
                "美团",
                "合成数码小件-美团App-2601080000999988887777",
                "42.00",
                "AGG_4",
            ),
        ]
    )

    app = create_app(db_path=tmp_path / "agg.db")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.post(
            "/api/imports",
            files=[("files", ("wechat_agg.csv", csv_bytes, "text/csv"))],
        ).status_code == 200

        txs = {t["external_tx_id"]: t for t in client.get("/api/transactions").json()}
        assert txs["AGG_1"]["display_title"] == "合成老火锅（总店）"
        assert txs["AGG_1"]["platform_tag"] == "美团"
        assert txs["AGG_1"]["is_aggregator"] is True
        assert txs["AGG_1"]["sub_merchant_label"] == "合成老火锅"
        assert txs["AGG_1"]["sub_merchant_key"] == "美团::合成老火锅"
        assert txs["AGG_1"]["category"] == "餐饮与外卖"

        assert txs["AGG_2"]["display_title"] == "合成鲜果茶"
        assert txs["AGG_2"]["sub_merchant_key"] == "美团::合成鲜果茶"
        assert txs["AGG_2"]["category"] == "咖啡茶饮"

        assert txs["AGG_3"]["display_title"] == "合成数码小件"
        assert txs["AGG_3"]["sub_merchant_key"] == "美团::合成数码小件"
        assert txs["AGG_3"]["category"] == "其他消费"

        # Unclassified overview group must flag 美团 as an aggregator platform
        ov_before = client.get("/api/overview?month=all").json()
        meituan_unclassified = [
            u for u in ov_before["unclassified_merchants"] if u["norm_merchant"] == "美团"
        ]
        assert len(meituan_unclassified) == 1
        assert meituan_unclassified[0]["is_aggregator"] is True

        # Remember sub-merchant on AGG_3 -> auto-classifies AGG_4 without touching AGG_1 / AGG_2
        assert client.post(
            f"/api/transactions/{txs['AGG_3']['id']}/classify",
            json={"category": "网购与商超日用", "remember_merchant": True},
        ).status_code == 200

        rules = client.get("/api/merchant-rules").json()
        assert len(rules) == 1
        assert rules[0]["norm_merchant"] == "美团::合成数码小件"

        txs_after = {t["external_tx_id"]: t for t in client.get("/api/transactions").json()}
        assert txs_after["AGG_3"]["category"] == "网购与商超日用"
        assert txs_after["AGG_4"]["category"] == "网购与商超日用"
        assert txs_after["AGG_4"]["category_source"] == "merchant_rule"
        assert txs_after["AGG_1"]["category"] == "餐饮与外卖"
        assert txs_after["AGG_2"]["category"] == "咖啡茶饮"


def test_semantic_name_classification_and_pure_order_id_display(tmp_path: Path) -> None:
    csv_bytes = _make_wechat_csv(
        [
            ("2026-10-01 12:00:00", "商户消费", "美团", "合成小厨·家常菜-美团App-260101000011112222", "18.00", "SEM_1"),
            ("2026-10-02 12:30:00", "商户消费", "美团", "合成风味大盘鸡-美团App-260101000011113333", "24.00", "SEM_2"),
            ("2026-10-03 14:00:00", "商户消费", "顺丰速运", "/", "18.00", "SEM_3"),
            ("2026-10-04 15:00:00", "商户消费", "合成菜鸟驿站", "/", "12.00", "SEM_4"),
            ("2026-10-05 16:00:00", "商户消费", "校园文印打印店", "/", "8.50", "SEM_5"),
            ("2026-10-06 17:00:00", "商户消费", "合成食品经营部", "/", "28.00", "SEM_6"),
            ("2026-10-07 10:00:00", "商户消费", "中移金科", "/", "50.00", "SEM_7"),
            ("2026-10-08 11:00:00", "商户消费", "B&C烘焙体验店", "/", "45.00", "SEM_8"),
            ("2026-10-09 19:00:00", "商户消费", "拼多多", "商户单号XP2601010000999988887777", "29.90", "SEM_9"),
            ("2026-10-10 08:30:00", "商户消费", "老街私家熟食", "/", "22.00", "SEM_10"),
        ]
    )

    app = create_app(db_path=tmp_path / "semantic.db")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.post(
            "/api/imports",
            files=[("files", ("wechat_semantic.csv", csv_bytes, "text/csv"))],
        ).status_code == 200

        txs = {t["external_tx_id"]: t for t in client.get("/api/transactions").json()}

        assert txs["SEM_1"]["category"] == "餐饮与外卖"
        assert txs["SEM_1"]["display_title"] == "合成小厨·家常菜"
        assert txs["SEM_1"]["platform_tag"] == "美团"

        assert txs["SEM_2"]["category"] == "餐饮与外卖"
        assert txs["SEM_3"]["category"] == "网购与商超日用"
        assert txs["SEM_4"]["category"] == "网购与商超日用"
        assert txs["SEM_5"]["category"] == "网购与商超日用"
        assert txs["SEM_6"]["category"] == "网购与商超日用"
        assert txs["SEM_7"]["category"] == "住房水电物业"
        assert txs["SEM_8"]["category"] == "餐饮与外卖"
        assert txs["SEM_10"]["category"] == "餐饮与外卖"

        assert txs["SEM_9"]["category"] == "网购与商超日用"
        assert txs["SEM_9"]["display_title"] == "拼多多"
        assert txs["SEM_9"]["platform_tag"] == ""

        for key in ("SEM_1", "SEM_3", "SEM_7", "SEM_9", "SEM_10"):
            c3_steps = [s for s in txs[key]["rule_trace"] if s["rule_id"] == "C3"]
            assert len(c3_steps) == 1
            assert "根据名称特征" in c3_steps[0]["detail"]


def test_keyword_rules_priority_force_expense_and_tx_type_precedence(tmp_path: Path) -> None:
    alipay_csv = "\n".join(
        [
            "支付宝交易明细记录",
            "交易时间,交易分类,交易对方,对方账号,商品说明,收/支,金额,收/付款方式,交易状态,交易订单号,商家订单号,备注",
            "2026-10-05 12:00:00,餐饮美食,良品铺子,shop@example.invalid,零食礼包,支出,19.80,账户余额,交易成功,ALI_1,M_ALI_1,/",
        ]
    ).encode("utf-8-sig")

    wechat_csv = _make_wechat_csv(
        [
            ("2026-10-06 15:00:00", "商户消费", "合成特色店A区", "合成无名物品", "32.00", "KW_1"),
            ("2026-10-07 10:00:00", "商户消费", "某理财测试商户", "历史误标消费", "100.00", "FE_1"),
        ]
    )

    app = create_app(db_path=tmp_path / "kw_rules.db")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.post(
            "/api/imports",
            files=[
                ("files", ("alipay_prec.csv", alipay_csv, "text/csv")),
                ("files", ("wechat_kw.csv", wechat_csv, "text/csv")),
            ],
        ).status_code == 200

        # 1. Merchant/product Pass 1A ("良品铺子" -> 网购与商超日用) beats coarse Alipay tx_type ("餐饮美食")
        txs = {t["external_tx_id"]: t for t in client.get("/api/transactions").json()}
        assert txs["ALI_1"]["category"] == "网购与商超日用"
        assert txs["FE_1"]["accounting_role"] == "excluded_internal"
        assert txs["FE_1"]["effective_cny_cents"] == 0

        # 2. Create custom keyword rule -> auto-classifies KW_1 via C2c, survives reset, updates, and deletes cleanly
        r_kw = client.post(
            "/api/keyword-rules",
            json={"keyword": "合成特色店", "category": "咖啡茶饮"},
        )
        assert r_kw.status_code == 200
        kw_rule_id = r_kw.json()["rule_id"]

        txs2 = {t["external_tx_id"]: t for t in client.get("/api/transactions").json()}
        assert txs2["KW_1"]["category"] == "咖啡茶饮"
        assert txs2["KW_1"]["category_source"] == "keyword_rule"
        assert any(s["rule_id"] == "C2c" for s in txs2["KW_1"]["rule_trace"])

        # Ledger reset must preserve keyword_category_rules
        assert client.post("/api/ledger/reset").status_code == 200
        assert len(client.get("/api/keyword-rules").json()) == 1

        # Re-import applies persisted keyword rule, then update keyword rule category
        assert client.post(
            "/api/imports",
            files=[("files", ("wechat_kw.csv", wechat_csv, "text/csv"))],
        ).status_code == 200
        assert client.post(
            "/api/keyword-rules",
            json={"keyword": "合成特色店", "category": "餐饮与外卖"},
        ).status_code == 200
        txs3 = {t["external_tx_id"]: t for t in client.get("/api/transactions").json()}
        assert txs3["KW_1"]["category"] == "餐饮与外卖"

        # 3. Single-tx override + DELETE /api/transactions/{id}/classify restores C2c keyword rule,
        #    and deleting the keyword rule reverts back to fallback rule
        assert client.post(
            f"/api/transactions/{txs3['KW_1']['id']}/classify",
            json={"category": "服饰美妆", "remember_merchant": False},
        ).status_code == 200
        assert (
            {t["external_tx_id"]: t for t in client.get("/api/transactions").json()}["KW_1"][
                "category_source"
            ]
            == "tx_override"
        )
        assert client.delete(f"/api/transactions/{txs3['KW_1']['id']}/classify").status_code == 200
        txs4 = {t["external_tx_id"]: t for t in client.get("/api/transactions").json()}
        assert txs4["KW_1"]["category"] == "餐饮与外卖"
        assert txs4["KW_1"]["category_source"] == "keyword_rule"

        assert client.delete(f"/api/keyword-rules/{kw_rule_id}").json()["deleted"] is True
        txs5 = {t["external_tx_id"]: t for t in client.get("/api/transactions").json()}
        assert txs5["KW_1"]["category"] == "其他消费"
        assert txs5["KW_1"]["category_source"] == "rule"

        # 4. U3 force_expense restores excluded_internal back into net_expense & keeps waterfall invariant
        assert client.post(
            f"/api/transactions/{txs3['FE_1']['id']}/flag",
            json={"flag": "force_expense"},
        ).status_code == 200
        txs6 = {t["external_tx_id"]: t for t in client.get("/api/transactions").json()}
        assert txs6["FE_1"]["accounting_role"] == "net_expense"
        assert txs6["FE_1"]["user_flag"] == "force_expense"
        assert txs6["FE_1"]["effective_cny_cents"] == 10000
        assert any(s["rule_id"] == "U3" for s in txs6["FE_1"]["rule_trace"])

        ov = client.get("/api/overview?month=all").json()
        assert ov["net_expense_cents"] == 13200  # 32.00 (KW_1) + 100.00 (restored FE_1)
        assert ov["raw_expense_cents"] - ov["excluded_total_cents"] == ov["net_expense_cents"]
