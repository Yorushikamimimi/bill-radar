"""Shared parser types, exceptions, and format dispatcher."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ParsedTransaction:
    fingerprint: str
    channel: str  # 'wechat' | 'alipay' | 'bank_csv'
    account_label: str
    external_tx_id: str
    tx_time: str
    post_time: str
    direction: str  # 'expense' | 'income' | 'neutral'
    orig_currency: str
    orig_amount_cents: int
    cny_amount_cents: int
    fx_rate_used: str
    fx_source: str  # 'native' | 'static_table' | 'manual'
    raw_merchant: str
    norm_merchant: str
    tx_type: str
    payment_method: str
    raw_status: str
    raw_remark: str
    raw_payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedFileResult:
    file_name: str
    file_sha256: str
    channel: str
    transactions: list[ParsedTransaction]


class ZipPasswordRequiredError(Exception):
    """Raised when an encrypted ZIP archive needs a password or the given one failed."""

    def __init__(self, file_name: str, reason: str = "missing") -> None:
        self.file_name = file_name
        self.reason = reason  # 'missing' | 'invalid'
        msg = (
            f"压缩包 {file_name} 需要 6 位提取码才能在内存中解压"
            if reason == "missing"
            else f"压缩包 {file_name} 提取码不正确，请重新输入"
        )
        super().__init__(msg)


class CsvMappingRequiredError(Exception):
    """Raised when a generic CSV has unknown column headers and needs user mapping."""

    def __init__(
        self,
        file_name: str,
        headers: list[str],
        sample_rows: list[list[str]],
    ) -> None:
        self.file_name = file_name
        self.headers = headers
        self.sample_rows = sample_rows
        super().__init__(f"文件 {file_name} 需要手动指定列映射关系")


class UnsupportedBillFormatError(Exception):
    """Raised when a file cannot be recognized as a supported bill format."""


def sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def normalize_datetime_str(raw: str) -> str:
    """Normalize date/time string into 'YYYY-MM-DD HH:MM:SS'."""
    text = raw.strip().replace("/", "-")
    if not text:
        return ""
    if len(text) == 10:
        return f"{text} 00:00:00"
    if len(text) == 16:
        return f"{text}:00"
    return text[:19]


def decode_text_auto(content: bytes) -> str:
    """Decode Chinese CSV bytes handling UTF-8 BOM and GB18030/GBK transparently."""
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            return content.decode(enc)
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", errors="replace")


def parse_file_bytes(
    *,
    file_name: str,
    content: bytes,
    zip_passwords: dict[str, str] | None = None,
    csv_mapping: dict[str, Any] | None = None,
    saved_templates: list[dict[str, Any]] | None = None,
    manual_rates: dict[str, str] | None = None,
) -> list[ParsedFileResult]:
    """Sniff and parse an uploaded file (or ZIP archive) into ParsedFileResult list."""
    from bill_radar.parsers.alipay import is_alipay_text, parse_alipay_csv
    from bill_radar.parsers.archive import extract_zip_in_memory
    from bill_radar.parsers.generic_csv import parse_generic_csv
    from bill_radar.parsers.wechat import is_wechat_text, parse_wechat_csv, parse_wechat_xlsx

    lower = file_name.lower()
    if lower.endswith(".zip"):
        pwd = (zip_passwords or {}).get(file_name)
        members = extract_zip_in_memory(file_name=file_name, content=content, password=pwd)
        results: list[ParsedFileResult] = []
        for member_name, member_bytes in members:
            sub_results = parse_file_bytes(
                file_name=member_name,
                content=member_bytes,
                zip_passwords=zip_passwords,
                csv_mapping=csv_mapping,
                saved_templates=saved_templates,
                manual_rates=manual_rates,
            )
            results.extend(sub_results)
        return results

    file_hash = sha256_bytes(content)

    if lower.endswith(".xlsx"):
        txs = parse_wechat_xlsx(content=content, manual_rates=manual_rates)
        return [
            ParsedFileResult(
                file_name=file_name,
                file_sha256=file_hash,
                channel="wechat",
                transactions=txs,
            )
        ]

    if lower.endswith(".csv"):
        text = decode_text_auto(content)
        if is_wechat_text(text):
            txs = parse_wechat_csv(text=text, manual_rates=manual_rates)
            channel = "wechat"
        elif is_alipay_text(text):
            txs = parse_alipay_csv(text=text, manual_rates=manual_rates)
            channel = "alipay"
        else:
            txs = parse_generic_csv(
                file_name=file_name,
                text=text,
                csv_mapping=csv_mapping,
                saved_templates=saved_templates,
                manual_rates=manual_rates,
            )
            channel = "bank_csv"
        return [
            ParsedFileResult(
                file_name=file_name,
                file_sha256=file_hash,
                channel=channel,
                transactions=txs,
            )
        ]

    raise UnsupportedBillFormatError(f"暂不支持的文件格式：{file_name}（1.0 支持 .xlsx / .csv / .zip）")
