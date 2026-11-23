"""Merchant normalization, money parsing to integer cents, and deterministic fingerprints."""

from __future__ import annotations

import hashlib
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

_CHANNEL_PREFIX_RE = re.compile(
    r"^(?:财付通|微信支付|微信|支付宝|网联|银联|快捷支付|云闪付)\s*[-－—:_/]+\s*",
    re.IGNORECASE,
)
_TRAILING_ORDER_CODE_RE = re.compile(r"\s*[*#]\s*\d{2,}\b")
_TRAILING_STORE_NUM_RE = re.compile(r"\s*(?:\(\d{3,6}\)|（\d{3,6}）|#\d+)\s*$")
_MULTI_SPACE_RE = re.compile(r"\s+")
_PUNCT_CLEAN_RE = re.compile(r"[,，*]+")


def clean_cell(value: object) -> str:
    """Strip BOM, trailing tabs/spaces, and full-width spaces from raw bill cells."""
    if value is None:
        return ""
    text = str(value).replace("\ufeff", "").replace("\u3000", " ").replace("\t", " ")
    return text.strip()


def parse_amount_to_cents(raw: object) -> int:
    """Parse monetary string (e.g. '¥32.00', '1,200.50', '-15.20') into non-negative integer cents."""
    text = clean_cell(raw)
    if not text or text in {"/", "-", "--"}:
        return 0
    cleaned = re.sub(r"[¥￥$€£,\s]", "", text)
    if cleaned.startswith("+"):
        cleaned = cleaned[1:]
    if cleaned.startswith("-"):
        cleaned = cleaned[1:]
    try:
        dec = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid monetary amount: {raw!r}") from exc
    cents = int((dec * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return abs(cents)


def normalize_merchant(raw_merchant: str) -> str:
    """Normalize merchant names across channels while preserving meaningful identifiers."""
    text = clean_cell(raw_merchant)
    if not text:
        return "UNKNOWN"
    text = _CHANNEL_PREFIX_RE.sub("", text)
    text = _TRAILING_ORDER_CODE_RE.sub("", text)
    text = _TRAILING_STORE_NUM_RE.sub("", text)
    text = _PUNCT_CLEAN_RE.sub(" ", text)
    text = _MULTI_SPACE_RE.sub(" ", text).strip()
    return text.upper() if text else "UNKNOWN"


def make_fingerprint(
    *,
    channel: str,
    external_tx_id: str,
    tx_time: str,
    direction: str,
    orig_currency: str,
    orig_amount_cents: int,
    raw_merchant: str,
    occurrence_idx: int = 0,
) -> str:
    """Generate a deterministic SHA-256 fingerprint for idempotent imports."""
    ext_id = clean_cell(external_tx_id)
    if ext_id:
        key = f"ext|{channel}|{ext_id}"
    else:
        key = (
            f"val|{channel}|{clean_cell(tx_time)}|{direction}|{orig_currency.upper()}|"
            f"{orig_amount_cents}|{clean_cell(raw_merchant)}|{occurrence_idx}"
        )
    return hashlib.sha256(key.encode("utf-8")).hexdigest()
