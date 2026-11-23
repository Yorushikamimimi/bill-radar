"""Alipay statement parser (GB18030/GBK and UTF-8 CSV exports)."""

from __future__ import annotations

import csv
import io
from collections import Counter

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


def is_alipay_text(text: str) -> bool:
    head = "\n".join(text.splitlines()[:30])
    return "支付宝交易" in head or ("交易订单号" in head and "商品说明" in head and "收/付款方式" in head)


def _map_direction(raw_dir: str) -> str:
    val = clean_cell(raw_dir)
    if val == "支出":
        return "expense"
    if val == "收入":
        return "income"
    return "neutral"


def parse_alipay_csv(
    *, text: str, manual_rates: dict[str, str] | None = None
) -> list[ParsedTransaction]:
    reader = csv.reader(io.StringIO(text))
    rows = [[clean_cell(c) for c in row] for row in reader]

    header_idx: int | None = None
    headers: list[str] = []
    for idx, row in enumerate(rows[:45]):
        cleaned = [clean_cell(c) for c in row]
        if "交易时间" in cleaned and "收/支" in cleaned and ("金额" in cleaned or "金额(元)" in cleaned):
            header_idx = idx
            headers = cleaned
            break

    if header_idx is None:
        raise UnsupportedBillFormatError("未在支付宝账单中找到表头（交易时间 / 收/支 / 金额）")

    col_idx = {name: i for i, name in enumerate(headers) if name}
    amount_col = "金额" if "金额" in col_idx else "金额(元)"
    order_col = "交易订单号" if "交易订单号" in col_idx else "交易号"
    merchant_order_col = "商家订单号" if "商家订单号" in col_idx else "商户订单号"

    def get_col(row_cells: list[str], name: str) -> str:
        pos = col_idx.get(name)
        if pos is None or pos >= len(row_cells):
            return ""
        return clean_cell(row_cells[pos])

    occurrence_counter: Counter[tuple[str, str, int, str]] = Counter()
    parsed: list[ParsedTransaction] = []

    for row_cells in rows[header_idx + 1 :]:
        if not any(row_cells):
            continue
        first_cell = row_cells[0] if row_cells else ""
        if first_cell.startswith("---") or first_cell.startswith("已导出共") or first_cell.startswith("导出时间"):
            break

        tx_time_raw = get_col(row_cells, "交易时间")
        if not tx_time_raw:
            continue

        tx_time = normalize_datetime_str(tx_time_raw)
        tx_type = get_col(row_cells, "交易分类")
        counterparty = get_col(row_cells, "交易对方")
        counterparty_account = get_col(row_cells, "对方账号")
        product = get_col(row_cells, "商品说明")
        direction = _map_direction(get_col(row_cells, "收/支"))
        amount_cents = parse_amount_to_cents(get_col(row_cells, amount_col))
        payment_method = get_col(row_cells, "收/付款方式")
        raw_status = get_col(row_cells, "交易状态")
        external_tx_id = get_col(row_cells, order_col)
        merchant_order_id = get_col(row_cells, merchant_order_col)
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
            channel="alipay",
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
                channel="alipay",
                account_label="支付宝",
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
                    "counterparty_account": counterparty_account,
                    "product": product,
                    "merchant_order_id": merchant_order_id,
                    "raw_direction": get_col(row_cells, "收/支"),
                },
            )
        )

    return parsed
