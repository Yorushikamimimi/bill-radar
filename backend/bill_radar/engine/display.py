"""Display title cleaning and aggregator platform sub-merchant helpers."""

from __future__ import annotations

import re
from typing import Any

AGGREGATOR_MERCHANTS: frozenset[str] = frozenset(
    {
        "美团",
        "美团点评",
        "美团外卖",
        "美团平台商户",
        "美团收银",
        "大众点评",
        "淘宝",
        "淘宝平台商户",
        "天猫",
        "拼多多",
        "拼多多平台商户",
        "京东",
        "京东商城",
        "抖音",
        "抖音电商",
        "饿了么",
        "小红书",
    }
)

_GENERIC_PRODUCT_NOISE: frozenset[str] = frozenset(
    {
        "/",
        "-",
        "--",
        "无",
        "商品",
        "商户消费",
        "扫二维码付款",
        "二维码收付款",
        "转账",
        "微信红包",
        "群收款",
    }
)

_TRAILING_PLATFORM_APP_RE = re.compile(
    r"\s*[-－—]\s*(?:美团买单|美团外卖|美团点餐|美团团购|美团闪购|美团单车|美团点评|美团App|大众点评App|淘宝App|天猫App|拼多多App|京东App|抖音App|饿了么App|微信小程序|App)(?:\b|[-－—\s].*)$",
    re.IGNORECASE,
)
_TRAILING_ORDER_LABEL_RE = re.compile(r"\s*订单(?:编号|号)?[:：]?\s*[A-Za-z0-9_-]{8,}$")
_TRAILING_PLATFORM_DIGITS_RE = re.compile(
    r"\s*[-－—_\s]+(?:美团|淘宝|天猫|拼多多|京东|饿了么|抖音)?[-－—_\s]*\d{8,}[A-Za-z0-9_-]*$"
)
_TRAILING_SEPARATORS_RE = re.compile(r"[-－—_/\s]+$")
_TRAILING_PARENS_RE = re.compile(r"^(.*?)\s*[（(][^()（）]+[）)]\s*$")
_PURE_ORDER_ID_RE = re.compile(
    r"^(?:商户单号|交易单号|订单编号|订单号|单号|流水号|NO\.?|#)?[:：\s_-]*[A-Za-z]{0,4}\d{8,}[A-Za-z0-9_-]*$",
    re.IGNORECASE,
)


def is_aggregator_merchant(norm_merchant: str) -> bool:
    """Return True if the normalized merchant is a multi-category aggregator platform."""
    return (norm_merchant or "").strip().upper() in AGGREGATOR_MERCHANTS


def clean_product_title(product: str) -> str:
    """Strip noisy platform suffixes and long numeric order IDs from product descriptions."""
    text = (product or "").strip()
    if not text or text in _GENERIC_PRODUCT_NOISE or _PURE_ORDER_ID_RE.match(text):
        return ""

    cleaned = _TRAILING_PLATFORM_APP_RE.sub("", text).strip()
    cleaned = _TRAILING_ORDER_LABEL_RE.sub("", cleaned).strip()
    cleaned = _TRAILING_PLATFORM_DIGITS_RE.sub("", cleaned).strip()
    cleaned = _TRAILING_SEPARATORS_RE.sub("", cleaned).strip()

    if not cleaned or cleaned in _GENERIC_PRODUCT_NOISE or _PURE_ORDER_ID_RE.match(cleaned):
        return ""
    return cleaned


def extract_sub_merchant_label(cleaned_product: str) -> str:
    """Extract a stable sub-merchant / item label for aggregator transactions."""
    text = (cleaned_product or "").strip()
    if not text:
        return ""

    match = _TRAILING_PARENS_RE.match(text)
    if match:
        prefix = match.group(1).strip()
        if len(prefix) >= 2:
            text = prefix

    return text[:32].strip()


def extract_display_info(raw_merchant: str, norm_merchant: str, product: str) -> dict[str, Any]:
    """Compute UI-friendly primary/secondary display labels and sub-merchant metadata."""
    cleaned = clean_product_title(product)
    agg = is_aggregator_merchant(norm_merchant)
    raw_clean = (raw_merchant or "").strip()

    if agg and cleaned:
        display_title = cleaned
        display_subtitle = ""
        platform_tag = raw_clean
        sub_label = extract_sub_merchant_label(cleaned)
        sub_key = f"{norm_merchant}::{sub_label.upper()}" if sub_label else ""
    else:
        display_title = raw_clean or cleaned or "未知商户"
        display_subtitle = cleaned if (cleaned and cleaned != display_title) else ""
        platform_tag = ""
        sub_label = ""
        sub_key = ""

    return {
        "display_title": display_title,
        "display_subtitle": display_subtitle,
        "platform_tag": platform_tag,
        "is_aggregator": agg,
        "sub_merchant_key": sub_key,
        "sub_merchant_label": sub_label,
    }
