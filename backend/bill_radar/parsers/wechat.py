"""WeChat Pay statement parser (.xlsx and .csv exports)."""

from __future__ import annotations

import csv
import io
from collections import Counter

import openpyxl

from bill_radar.engine.fx import convert_to_cny_cents
from bill_radar.engine.normalizer import (
    clean_cell,
    make_fingerprint,
    normalize_merchant,
    parse_amount_to_cents,
)
from bill_radar.parsers.base import (
    ParsedTransaction,
    UnsupportedBillFormatError,
    normalize_datetime_str,
)


def is_wechat_text(text: str) -> bool:
    head = "\n".join(text.splitlines()[:25])
    return "微信支付账单" in head or ("交易时间" in head and "金额(元)" in head and "交易单号" in head)


def _map_direction(raw_dir: str) -> str:
    val = clean_cell(raw_dir)
    if val == "支出":
        return "expense"
    if val == "收入":
        return "income"
    return "neutral"


def _parse_rows(
    rows: list[list[str]],
    *,
    manual_rates: dict[str, str] | None = None,
) -> list[ParsedTransaction]:
    header_idx: int | None = None
    headers: list[str] = []
    for idx, row in enumerate(rows[:40]):
        cleaned = [clean_cell(c) for c in row]
        if "交易时间" in cleaned and ("金额(元)" in cleaned or "金额" in cleaned):
            header_idx = idx
            headers = cleaned
            break

    if header_idx is None:
        raise UnsupportedBillFormatError("未在微信账单中找到表头（交易时间 / 金额(元)）")

    col_idx = {name: i for i, name in enumerate(headers) if name}
    amount_col = "金额(元)" if "金额(元)" in col_idx else "金额"

    def get_col(row_cells: list[str], name: str) -> str:
        pos = col_idx.get(name)
        if pos is None or pos >= len(row_cells):
            return ""
        return clean_cell(row_cells[pos])

    occurrence_counter: Counter[tuple[str, str, int, str]] = Counter()
    parsed: list[ParsedTransaction] = []

    for row_cells in rows[header_idx + 1 :]:
        if not any(clean_cell(c) for c in row_cells):
            continue
        tx_time_raw = get_col(row_cells, "交易时间")
        if not tx_time_raw or tx_time_raw.startswith("-"):
            continue
        tx_time = normalize_datetime_str(tx_time_raw)
        tx_type = get_col(row_cells, "交易类型")
        counterparty = get_col(row_cells, "交易对方")
        product = get_col(row_cells, "商品")
        direction = _map_direction(get_col(row_cells, "收/支"))
        amount_cents = parse_amount_to_cents(get_col(row_cells, amount_col))
        payment_method = get_col(row_cells, "支付方式")
        raw_status = get_col(row_cells, "当前状态")
        external_tx_id = get_col(row_cells, "交易单号")
        merchant_order_id = get_col(row_cells, "商户单号")
        remark = get_col(row_cells, "备注")

        raw_merchant = counterparty if counterparty and counterparty != "/" else (product or tx_type)
        norm_merchant = normalize_merchant(raw_merchant)
        tx_month = tx_time[:7]
        fx_res = convert_to_cny_cents(
            orig_amount_cents=amount_cents,
            orig_currency="CNY",
            tx_month=tx_month,
            native_cny_cents=amount_cents,
            manual_rates=manual_rates,
        )

        occ_key = (tx_time, direction, amount_cents, raw_merchant)
        occ_idx = occurrence_counter[occ_key]
        occurrence_counter[occ_key] += 1

        fp = make_fingerprint(
            channel="wechat",
            external_tx_id=external_tx_id,
            tx_time=tx_time,
            direction=direction,
            orig_currency="CNY",
            orig_amount_cents=amount_cents,
            raw_merchant=raw_merchant,
            occurrence_idx=occ_idx,
        )

        parsed.append(
            ParsedTransaction(
                fingerprint=fp,
                channel="wechat",
                account_label="微信支付",
                external_tx_id=external_tx_id,
                tx_time=tx_time,
                post_time=tx_time,
                direction=direction,
                orig_currency="CNY",
                orig_amount_cents=amount_cents,
                cny_amount_cents=fx_res.cny_cents,
                fx_rate_used=fx_res.rate_used,
                fx_source=fx_res.fx_source,
                raw_merchant=raw_merchant,
                norm_merchant=norm_merchant,
                tx_type=tx_type,
                payment_method=payment_method,
                raw_status=raw_status,
                raw_remark=remark,
                raw_payload={
                    "counterparty": counterparty,
                    "product": product,
                    "merchant_order_id": merchant_order_id,
                    "raw_direction": get_col(row_cells, "收/支"),
                },
            )
        )

    return parsed


def parse_wechat_xlsx(
    *, content: bytes, manual_rates: dict[str, str] | None = None
) -> list[ParsedTransaction]:
    wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
    ws = wb.active
    rows = [[clean_cell(cell) for cell in row] for row in ws.iter_rows(values_only=True)]
    return _parse_rows(rows, manual_rates=manual_rates)


def parse_wechat_csv(
    *, text: str, manual_rates: dict[str, str] | None = None
) -> list[ParsedTransaction]:
    reader = csv.reader(io.StringIO(text))
    rows = [[clean_cell(c) for c in row] for row in reader]
    return _parse_rows(rows, manual_rates=manual_rates)
