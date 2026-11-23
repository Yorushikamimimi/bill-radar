"""YAML rule loaders with caching."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from bill_radar.config import RULES_DIR


def _load_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Expected mapping in rule file {path}")
    return data


@lru_cache(maxsize=1)
def load_fx_rates_table() -> dict[str, dict[str, str]]:
    data = _load_yaml(RULES_DIR / "fx_rates.yaml")
    currencies = data.get("currencies", {})
    return {
        str(cur).upper(): {str(k): str(v) for k, v in rates.items()}
        for cur, rates in currencies.items()
    }


@lru_cache(maxsize=1)
def load_categories_rules() -> dict[str, Any]:
    return _load_yaml(RULES_DIR / "categories.yaml")


@lru_cache(maxsize=1)
def load_subscriptions_lexicon() -> dict[str, Any]:
    return _load_yaml(RULES_DIR / "subscriptions.yaml")


def get_canonical_categories() -> list[str]:
    """Return ordered list of canonical 12 expense categories including fallback."""
    cfg = load_categories_rules()
    names = [str(item["name"]) for item in cfg.get("categories", [])]
    fallback = str(cfg.get("fallback_category", "其他消费"))
    if fallback not in names:
        names.append(fallback)
    return names
