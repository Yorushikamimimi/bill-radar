"""Generic domestic bank & overseas credit card CSV parser with preset/template mapping."""

from __future__ import annotations

import csv
import io
from collections import Counter
from typing import Any

from bill_radar.engine.fx import convert_to_cny_cents
from bill_radar.engine.normalizer import (
    clean_cell,
    make_fingerprint,
    normalize_merchant,
    parse_amount_to_cents,
)
from bill_radar.parsers.base import (
    CsvMappingRequiredError,
    ParsedTransaction,
    UnsupportedBillFormatError,
    normalize_datetime_str,
)


def _match_preset(headers: list[str]) -> dict[str, Any] | None:
    hset = {h.strip() for h in headers}
    if {"交易日", "记账日", "交易摘要", "交易金额", "记账金额"}.issubset(hset):
        return {
            "preset_name": "cmb_credit",
            "date_col": "交易日",
            "post_date_col": "记账日",
            "merchant_col": "交易摘要",
            "card_last4_col": "卡号末四位" if "卡号末四位" in hset else "",
            "currency_col": "交易币种" if "交易币种" in hset else "",
            "amount_col": "交易金额",
            "cny_currency_col": "记账币种" if "记账币种" in hset else "",
            "cny_amount_col": "记账金额",
            "default_currency": "CNY",
            "account_label": "招商银行信用卡",
            "negative_is_income": True,
        }
    if {"Transaction Date", "Description", "Currency", "Amount"}.issubset(hset):
        return {
            "preset_name": "overseas_usd",
            "date_col": "Transaction Date",
            "post_date_col": "Post Date" if "Post Date" in hset else "",
            "merchant_col": "Description",
            "card_last4_col": "",
            "currency_col": "Currency",
            "amount_col": "Amount",
            "cny_currency_col": "",
            "cny_amount_col": "",
            "default_currency": "USD",
            "account_label": "海外信用卡",
            "negative_is_income": True,
        }
    return None


def _match_saved_template(
    headers: list[str], saved_templates: list[dict[str, Any]] | None
) -> dict[str, Any] | None:
    if not saved_templates:
        return None
    sig = "|".join(h.strip() for h in headers)
    for tpl in saved_templates:
        if tpl.get("headers_signature") == sig:
            return tpl.get("mapping")
    return None


def parse_generic_csv(
    *,
    file_name: str,
    text: str,
    csv_mapping: dict[str, Any] | None = None,
    saved_templates: list[dict[str, Any]] | None = None,
    manual_rates: dict[str, str] | None = None,
) -> list[ParsedTransaction]:
    reader = csv.reader(io.StringIO(text))
    rows = [[clean_cell(c) for c in row] for row in reader if any(clean_cell(c) for c in row)]
    if not rows:
        raise UnsupportedBillFormatError(f"CSV 文件 {file_name} 为空")

    headers = rows[0]
    data_rows = rows[1:]
    mapping = csv_mapping or _match_saved_template(headers, saved_templates) or _match_preset(headers)
    if mapping is None:
        raise CsvMappingRequiredError(
            file_name=file_name,
            headers=headers,
            sample_rows=data_rows[:5],
        )

    col_idx = {name: i for i, name in enumerate(headers) if name}

    def get_col(row_cells: list[str], col_name: str | None) -> str:
        if not col_name:
            return ""
        pos = col_idx.get(col_name)
        if pos is None or pos >= len(row_cells):
            return ""
        return clean_cell(row_cells[pos])

    date_col = mapping.get("date_col", "")
    post_date_col = mapping.get("post_date_col", "")
    merchant_col = mapping.get("merchant_col", "")
    amount_col = mapping.get("amount_col", "")
    if not date_col or not merchant_col or not amount_col or date_col not in col_idx or merchant_col not in col_idx or amount_col not in col_idx:
        raise CsvMappingRequiredError(
            file_name=file_name,
            headers=headers,
            sample_rows=data_rows[:5],
        )

    currency_col = mapping.get("currency_col", "")
    default_currency = str(mapping.get("default_currency") or "CNY").upper()
    cny_currency_col = mapping.get("cny_currency_col", "")
    cny_amount_col = mapping.get("cny_amount_col", "")
    card_last4_col = mapping.get("card_last4_col", "")
    direction_col = mapping.get("direction_col", "")
    base_account_label = str(mapping.get("account_label") or "银行卡/海外卡")
    negative_is_income = bool(mapping.get("negative_is_income", True))

    occurrence_counter: Counter[tuple[str, str, int, str]] = Counter()
    parsed: list[ParsedTransaction] = []

    for row_cells in data_rows:
        tx_date_raw = get_col(row_cells, date_col)
        if not tx_date_raw:
            continue
        tx_time = normalize_datetime_str(tx_date_raw)
        post_raw = get_col(row_cells, post_date_col)
        post_time = normalize_datetime_str(post_raw) if post_raw else tx_time

        raw_merchant = get_col(row_cells, merchant_col)
        norm_merchant = normalize_merchant(raw_merchant)
        raw_amount_str = get_col(row_cells, amount_col)
        orig_amount_cents = parse_amount_to_cents(raw_amount_str)

        dir_val = get_col(row_cells, direction_col)
        if dir_val in {"收入", "贷", "CR", "CREDIT", "退款"}:
            direction = "income"
        elif dir_val in {"支出", "借", "DR", "DEBIT"}:
            direction = "expense"
        elif negative_is_income and raw_amount_str.strip().startswith("-"):
            direction = "income"
        else:
            direction = "expense"

        orig_currency = (get_col(row_cells, currency_col) or default_currency).upper()

        native_cny_cents: int | None = None
        if cny_amount_col:
            cny_cur = (get_col(row_cells, cny_currency_col) or "CNY").upper()
            cny_raw = get_col(row_cells, cny_amount_col)
            if cny_cur == "CNY" and cny_raw:
                native_cny_cents = parse_amount_to_cents(cny_raw)

        card_last4 = get_col(row_cells, card_last4_col)
        account_label = f"{base_account_label}({card_last4})" if card_last4 else base_account_label

        tx_month = tx_time[:7]
        fx_res = convert_to_cny_cents(
            orig_amount_cents=orig_amount_cents,
            orig_currency=orig_currency,
            tx_month=tx_month,
            native_cny_cents=native_cny_cents,
            manual_rates=manual_rates,
        )

        occ_key = (tx_time, direction, orig_amount_cents, raw_merchant)
        occ_idx = occurrence_counter[occ_key]
        occurrence_counter[occ_key] += 1

        fp = make_fingerprint(
            channel="bank_csv",
            external_tx_id="",
            tx_time=tx_time,
            direction=direction,
            orig_currency=orig_currency,
            orig_amount_cents=orig_amount_cents,
            raw_merchant=raw_merchant,
            occurrence_idx=occ_idx,
        )

        parsed.append(
            ParsedTransaction(
                fingerprint=fp,
                channel="bank_csv",
                account_label=account_label,
                external_tx_id="",
                tx_time=tx_time,
                post_time=post_time,
                direction=direction,
                orig_currency=orig_currency,
                orig_amount_cents=orig_amount_cents,
                cny_amount_cents=fx_res.cny_cents,
                fx_rate_used=fx_res.rate_used,
                fx_source=fx_res.fx_source,
                raw_merchant=raw_merchant,
                norm_merchant=norm_merchant,
                tx_type="银行卡入账",
                payment_method=account_label,
                raw_status="已入账",
                raw_remark="",
                raw_payload={
                    "card_last4": card_last4,
                    "post_time": post_time,
                    "raw_amount": raw_amount_str,
                    "native_cny_cents": native_cny_cents,
                    "preset": mapping.get("preset_name", "custom"),
                },
            )
        )

    return parsed
