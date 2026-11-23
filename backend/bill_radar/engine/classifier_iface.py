"""Classifier provider abstraction (1.0 deterministic rules; 2.0 optional local LLM slot)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Protocol

from bill_radar.rules.loader import load_categories_rules


_STRUCTURAL_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "餐饮与外卖",
        re.compile(
            r"(?:现炒|炭烤|铁板|秘制|正宗|老式).{0,5}(?:套饭|炒饭|盖饭|拌饭|炒面|拌面|汤面|烤鱼|烤肉|火锅|小炒)"
            r"|[\u4e00-\u9fff]{1,6}(?:面庄|饭庄|菜馆|小厨|酒家|熟食|早点|甜品店|烘培)"
        ),
    ),
    (
        "咖啡茶饮",
        re.compile(
            r"[\u4e00-\u9fff]{1,6}(?:茶饮|奶茶|果茶|柠檬茶|咖啡馆|咖啡厅|茶室|茶铺|饮品店|酸奶店)"
        ),
    ),
    (
        "网购与商超日用",
        re.compile(
            r"[\u4e00-\u9fff]{1,8}(?:食品经营部|副食店|副食商行|食杂店|小卖部|零食店|日杂店|百货店|百货商行|五金店|文具店|打印店|复印店|图文店|文印店|快递驿站|驿站|速运|物流)"
        ),
    ),
    (
        "医疗健康",
        re.compile(
            r"[\u4e00-\u9fff]{1,8}(?:大药房|药房|药店|诊所|门诊部|医院|卫生室|口腔诊所|眼科医院|体检中心|健身房|瑜伽馆|球馆)"
        ),
    ),
    (
        "服饰美妆",
        re.compile(
            r"[\u4e00-\u9fff]{1,8}(?:理发店|美发店|美发沙龙|造型店|发廊|美甲店|美睫店|美容院|干洗店|洗衣店|洗鞋店|服装店|服饰店|鞋店)"
        ),
    ),
    (
        "住房水电物业",
        re.compile(
            r"[\u4e00-\u9fff]{1,8}(?:物业管理|物业服务|自来水公司|供电公司|供电局|燃气公司|热力公司|长租公寓|公寓管理)"
        ),
    ),
]


@dataclass(frozen=True)
class CategoryPrediction:
    category: str
    confidence: str  # 'high' | 'medium' | 'fallback'
    matched_keyword: str = ""


class ClassifierProvider(Protocol):
    """Abstract classification interface reserved for 2.0 optional local Ollama fallback."""

    def classify(self, tx: dict[str, Any]) -> CategoryPrediction:
        ...


class DeterministicRuleClassifier:
    """1.0 zero-dependency deterministic keyword classifier backed by categories.yaml."""

    def __init__(self) -> None:
        cfg = load_categories_rules()
        self.fallback = str(cfg.get("fallback_category", "其他消费"))
        self.rules: list[tuple[str, list[str]]] = [
            (str(item["name"]), [str(k).upper() for k in item.get("keywords", [])])
            for item in cfg.get("categories", [])
        ]

    def _match_keywords(self, haystack: str) -> CategoryPrediction | None:
        if not haystack:
            return None
        for cat_name, keywords in self.rules:
            for kw in keywords:
                if kw and kw in haystack:
                    return CategoryPrediction(
                        category=cat_name,
                        confidence="high",
                        matched_keyword=kw,
                    )
        return None

    def classify(self, tx: dict[str, Any]) -> CategoryPrediction:
        payload = tx.get("raw_payload") or {}
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except ValueError:
                payload = {}

        primary_haystack = " ".join(
            [
                str(tx.get("norm_merchant", "")),
                str(tx.get("raw_merchant", "")),
                str(payload.get("product", "")),
                str(tx.get("raw_remark", "")),
            ]
        ).upper()
        tx_type_haystack = str(tx.get("tx_type", "")).upper()
        full_haystack = f"{primary_haystack} {tx_type_haystack}".strip()

        hit = self._match_keywords(primary_haystack) or self._match_keywords(tx_type_haystack)
        if hit is not None:
            return hit

        for cat_name, pattern in _STRUCTURAL_PATTERNS:
            match = pattern.search(full_haystack)
            if match:
                return CategoryPrediction(
                    category=cat_name,
                    confidence="medium",
                    matched_keyword=match.group(0),
                )

        return CategoryPrediction(category=self.fallback, confidence="fallback")
