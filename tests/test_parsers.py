"""Unit tests for WeChat, Alipay, encrypted ZIP, generic CSV parsers and idempotent SQLite ingestion."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bill_radar.db.repository import LedgerRepository
from bill_radar.parsers.base import (
    CsvMappingRequiredError,
    ZipPasswordRequiredError,
    parse_file_bytes,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def test_parse_all_synthetic_fixtures_and_idempotent_ingest(tmp_path: Path) -> None:
    golden = json.loads((FIXTURES / "golden_truth.json").read_text(encoding="utf-8"))
    db_path = tmp_path / "test_parsers.db"
    repo = LedgerRepository(db_path)

    try:
        total_parsed = 0
        total_skipped = 0
        for fname in golden["files"]:
            content = (FIXTURES / fname).read_bytes()
            results = parse_file_bytes(
                file_name=fname,
                content=content,
                zip_passwords={fname: golden["zip_password"]},
            )
            for res in results:
                total_parsed += len(res.transactions)
                summary = repo.insert_batch_and_transactions(
                    file_name=res.file_name,
                    file_sha256=res.file_sha256,
                    channel=res.channel,
                    transactions=res.transactions,
                )
                total_skipped += summary["skipped_dup_count"]

        raw_rows = repo.list_raw_transactions()
        assert total_parsed == golden["counts"]["total_parsed_rows"]
        assert total_skipped == golden["counts"]["skipped_fingerprint_dups_from_zip"]
        assert len(raw_rows) == golden["counts"]["unique_raw_transactions"]

        # Re-importing the exact same xlsx file must be skipped by file SHA-256
        xlsx_bytes = (FIXTURES / "wechat_2026_08_10.xlsx").read_bytes()
        res_dup = parse_file_bytes(file_name="wechat_2026_08_10.xlsx", content=xlsx_bytes)[0]
        dup_summary = repo.insert_batch_and_transactions(
            file_name=res_dup.file_name,
            file_sha256=res_dup.file_sha256,
            channel=res_dup.channel,
            transactions=res_dup.transactions,
        )
        assert dup_summary["status"] == "duplicate_file_skipped"
        assert len(repo.list_raw_transactions()) == golden["counts"]["unique_raw_transactions"]
    finally:
        repo.close()


def test_encrypted_zip_password_errors() -> None:
    zip_bytes = (FIXTURES / "wechat_protected_2026_10.zip").read_bytes()

    with pytest.raises(ZipPasswordRequiredError) as missing_exc:
        parse_file_bytes(file_name="wechat_protected_2026_10.zip", content=zip_bytes)
    assert missing_exc.value.reason == "missing"

    wrong_pwd = "999999"
    with pytest.raises(ZipPasswordRequiredError) as wrong_exc:
        parse_file_bytes(
            file_name="wechat_protected_2026_10.zip",
            content=zip_bytes,
            zip_passwords={"wechat_protected_2026_10.zip": wrong_pwd},
        )
    assert wrong_exc.value.reason == "invalid"
    assert wrong_pwd not in str(wrong_exc.value)


def test_alipay_gbk_no_mojibake_and_whitespace_cleaned() -> None:
    content = (FIXTURES / "alipay_2026_08_10.csv").read_bytes()
    res = parse_file_bytes(file_name="alipay_2026_08_10.csv", content=content)[0]
    assert res.channel == "alipay"
    assert len(res.transactions) == 13
    merchants = [t.raw_merchant for t in res.transactions]
    assert "百度网盘" in merchants
    assert "淘宝88VIP" in merchants
    assert "Apple Pay交通卡" in merchants
    for tx in res.transactions:
        assert not tx.raw_merchant.endswith(" ")
        assert "\t" not in tx.external_tx_id


def test_cmb_native_fx_and_overseas_static_fx() -> None:
    cmb_res = parse_file_bytes(
        file_name="cmb_credit_2026_08_10.csv",
        content=(FIXTURES / "cmb_credit_2026_08_10.csv").read_bytes(),
    )[0]
    tokyo = [t for t in cmb_res.transactions if "APP STORE TOKYO" in t.raw_merchant][0]
    assert tokyo.orig_currency == "JPY"
    assert tokyo.orig_amount_cents == 150000  # 1500 JPY * 100
    assert tokyo.cny_amount_cents == 7120
    assert tokyo.fx_source == "native"

    overseas_res = parse_file_bytes(
        file_name="overseas_card_2026_08_10.csv",
        content=(FIXTURES / "overseas_card_2026_08_10.csv").read_bytes(),
    )[0]
    aug_openai = overseas_res.transactions[0]
    assert aug_openai.orig_currency == "USD"
    assert aug_openai.orig_amount_cents == 2000
    assert aug_openai.cny_amount_cents == 14300
    assert aug_openai.fx_source == "static_table"


def test_unknown_csv_triggers_mapping_wizard_and_template_reuse(tmp_path: Path) -> None:
    csv_text = "Date,Store,Price\n2026-10-01,Test Coffee,25.50\n"
    raw_bytes = csv_text.encode("utf-8")

    with pytest.raises(CsvMappingRequiredError) as exc_info:
        parse_file_bytes(file_name="custom_bank.csv", content=raw_bytes)
    assert exc_info.value.headers == ["Date", "Store", "Price"]

    mapping = {
        "date_col": "Date",
        "merchant_col": "Store",
        "amount_col": "Price",
        "default_currency": "CNY",
        "account_label": "自定义银行卡",
    }
    res = parse_file_bytes(
        file_name="custom_bank.csv",
        content=raw_bytes,
        csv_mapping=mapping,
    )[0]
    assert len(res.transactions) == 1
    assert res.transactions[0].cny_amount_cents == 2550
    assert res.transactions[0].account_label == "自定义银行卡"

    repo = LedgerRepository(tmp_path / "tpl.db")
    try:
        repo.save_csv_template(name="MyBank", headers=["Date", "Store", "Price"], mapping=mapping)
        templates = repo.list_csv_templates()
        res_tpl = parse_file_bytes(
            file_name="custom_bank.csv",
            content=raw_bytes,
            saved_templates=templates,
        )[0]
        assert res_tpl.transactions[0].raw_merchant == "Test Coffee"
    finally:
        repo.close()
