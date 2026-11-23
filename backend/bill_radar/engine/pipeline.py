"""Core R1-R7 deterministic reconciliation pipeline and full ledger recomputer."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any

from bill_radar.db.repository import LedgerRepository
from bill_radar.engine.classifier_iface import ClassifierProvider, DeterministicRuleClassifier
from bill_radar.engine.display import extract_display_info
from bill_radar.engine.fx import convert_to_cny_cents
from bill_radar.engine.normalizer import parse_amount_to_cents

_INVALID_STATUS_KEYWORDS = ("交易关闭", "已撤销", "支付失败", "已关闭", "失败", "对方已退回")
_INTERNAL_TRANSFER_KEYWORDS = (
    "信用卡还款",
    "花呗还款",
    "花呗主动还款",
    "白条还款",
    "零钱通",
    "余额宝",
    "朝朝宝",
    "理财",
    "基金申购",
    "提现",
    "充值零钱",
    "零钱提现",
    "本人账户互转",
)
_PREPAID_TRANSIT_KEYWORDS = (
    "交通卡充值",
    "NFC交通卡",
    "一卡通充值",
    "公交卡充值",
    "校园卡充值",
)
_TRANSIT_KEYWORDS = ("乘车码", "地铁", "公交", "先乘后付", "深圳通")
_AA_REMARK_KEYWORDS = ("AA", "饭钱", "聚餐", "拼单", "打车", "电影票")
_CARD_LAST4_RE = re.compile(r"\((\d{4})\)|（(\d{4})）")
_PARTIAL_REFUND_STATUS_RE = re.compile(r"已退款\s*[(（][¥￥]?\s*([\d,.]+)[)）]")


def _parse_dt(ts: str) -> datetime:
    text = ts.strip()[:19]
    if len(text) == 10:
        return datetime.strptime(text, "%Y-%m-%d")
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")


def _extract_card_last4(text: str) -> str:
    m = _CARD_LAST4_RE.search(text or "")
    if not m:
        return ""
    return m.group(1) or m.group(2) or ""


def _wallet_uses_bank_card(payment_method: str) -> bool:
    pm = (payment_method or "").strip()
    if not pm:
        return False
    if any(skip in pm for skip in ("零钱通", "余额宝", "花呗", "亲属卡")):
        return False
    if pm == "零钱":
        return False
    return any(k in pm for k in ("银行", "信用卡", "储蓄卡", "借记卡")) or bool(_extract_card_last4(pm))


def _bank_implied_channel(raw_merchant: str) -> str:
    m = raw_merchant or ""
    if "财付通" in m or "微信" in m:
        return "wechat"
    if "支付宝" in m:
        return "alipay"
    return ""


def _merchants_similar(norm_a: str, norm_b: str) -> bool:
    if not norm_a or not norm_b:
        return False
    if norm_a == norm_b:
        return True
    if len(norm_a) >= 2 and norm_a in norm_b:
        return True
    if len(norm_b) >= 2 and norm_b in norm_a:
        return True
    return False


def _trace_step(rule_id: str, summary: str, detail: str) -> dict[str, str]:
    return {"rule_id": rule_id, "summary": summary, "detail": detail}


def recompute_ledger(
    repo: LedgerRepository,
    *,
    classifier: ClassifierProvider | None = None,
) -> dict[str, int]:
    """Deterministically recompute R1-R7 links, tx_effective_state, and subscription radar."""
    from bill_radar.engine.subscriptions import recompute_subscriptions

    clf = classifier or DeterministicRuleClassifier()
    raw_rows = repo.list_raw_transactions()
    overrides = repo.get_all_overrides()
    manual_rates = repo.get_manual_fx_rates()
    merchant_rules = repo.get_merchant_category_map()
    keyword_rules = [
        (str(r["keyword"]).upper(), str(r["keyword"]), str(r["category"]))
        for r in repo.list_keyword_category_rules()
        if str(r["keyword"]).strip()
    ]
    exclude_prepaid = repo.get_setting_bool("exclude_prepaid_transit", default=False)
    exclude_fixed_large = repo.get_setting_bool("exclude_fixed_large", default=False)

    # Working state keyed by tx_id
    tx_by_id: dict[int, dict[str, Any]] = {}
    states: dict[int, dict[str, Any]] = {}
    links: list[dict[str, Any]] = []

    for row in raw_rows:
        payload = json.loads(row["raw_payload_json"] or "{}")
        row_copy = dict(row)
        row_copy["raw_payload"] = payload
        tx_by_id[row["id"]] = row_copy

        tx_month = row["tx_time"][:7]
        if row["fx_source"] == "native":
            base_cny = int(row["cny_amount_cents"])
            eff_rate = str(row["fx_rate_used"])
            eff_source = "native"
        else:
            fx_res = convert_to_cny_cents(
                orig_amount_cents=int(row["orig_amount_cents"]),
                orig_currency=str(row["orig_currency"]),
                tx_month=tx_month,
                native_cny_cents=None,
                manual_rates=manual_rates,
            )
            base_cny = fx_res.cny_cents
            eff_rate = fx_res.rate_used
            eff_source = fx_res.fx_source

        trace: list[dict[str, str]] = []
        tx_cat_ov = overrides.get(f"tx_cat:{row['fingerprint']}")
        norm_merchant = str(row["norm_merchant"])
        disp = extract_display_info(
            str(row["raw_merchant"]),
            norm_merchant,
            str(payload.get("product", "")),
        )
        sub_key = str(disp["sub_merchant_key"])
        if tx_cat_ov is not None:
            category = str(tx_cat_ov["decision"])
            category_source = "tx_override"
            trace.append(
                _trace_step(
                    "C1",
                    "手动指定分类",
                    f"你已将此笔交易手动归类为「{category}」。",
                )
            )
        elif sub_key and sub_key in merchant_rules:
            category = merchant_rules[sub_key]
            category_source = "merchant_rule"
            trace.append(
                _trace_step(
                    "C2",
                    "命中子店记忆规则",
                    f"已按「{disp['sub_merchant_label']} → {category}」自动记忆归类（不影响同平台其他店铺）。",
                )
            )
        elif norm_merchant in merchant_rules:
            category = merchant_rules[norm_merchant]
            category_source = "merchant_rule"
            trace.append(
                _trace_step(
                    "C2",
                    "命中商户记忆规则",
                    f"已按「{norm_merchant} → {category}」自动记忆归类。",
                )
            )
        else:
            kw_haystack = " ".join(
                [
                    norm_merchant,
                    str(row["raw_merchant"]),
                    str(payload.get("product", "")),
                    str(row["raw_remark"]),
                ]
            ).upper()
            kw_hit: tuple[str, str] | None = None
            for kw_upper, kw_raw, kw_cat in keyword_rules:
                if kw_upper in kw_haystack:
                    kw_hit = (kw_raw, kw_cat)
                    break

            if kw_hit is not None:
                kw_raw, category = kw_hit
                category_source = "keyword_rule"
                trace.append(
                    _trace_step(
                        "C2c",
                        "命中自定义关键词规则",
                        f"包含关键词「{kw_raw}」，已按自定义规则归类为「{category}」。",
                    )
                )
            else:
                pred = clf.classify(row_copy)
                category = pred.category
                category_source = "rule"
                if pred.confidence != "fallback" and pred.matched_keyword:
                    trace.append(
                        _trace_step(
                            "C3",
                            "名称语义自动归类",
                            f"根据名称特征「{pred.matched_keyword}」自动归类为「{category}」。",
                        )
                    )

        direction = row["direction"]
        if direction == "expense":
            init_role = "net_expense"
            init_eff_cents = base_cny
        elif direction == "income":
            init_role = "net_income"
            init_eff_cents = base_cny
        else:
            init_role = "excluded_invalid"
            init_eff_cents = 0

        if row["orig_currency"] != "CNY":
            src_label = (
                "账单自带入账人民币"
                if eff_source == "native"
                else ("用户手动设置汇率" if eff_source == "manual" else "内置离线月度参考汇率")
            )
            trace.append(
                _trace_step(
                    "R7",
                    f"外币折算（{src_label}）",
                    f"原币种 {row['orig_currency']} {int(row['orig_amount_cents']) / 100:.2f}，按汇率 {eff_rate} 折算为 ¥{base_cny / 100:.2f}。",
                )
            )

        states[row["id"]] = {
            "tx_id": row["id"],
            "accounting_role": init_role,
            "effective_cny_cents": init_eff_cents,
            "category": category,
            "category_source": category_source,
            "user_flag": "",
            "is_pending_review": False,
            "effective_fx_rate": eff_rate,
            "effective_fx_source": eff_source,
            "effective_cny_base_cents": base_cny,
            "rule_trace": trace,
        }

    # --- R1: Invalid / Closed / Zero-yuan Authorization ---
    for tx_id, tx in tx_by_id.items():
        st = states[tx_id]
        product = str(tx["raw_payload"].get("product", ""))
        status = str(tx["raw_status"])
        is_zero_auth = int(tx["orig_amount_cents"]) == 0 and (
            tx["direction"] == "neutral" or "授权" in product or "签约" in status or "签约" in product
        )
        is_closed = any(kw in status for kw in _INVALID_STATUS_KEYWORDS)
        if is_closed or is_zero_auth or tx["direction"] == "neutral":
            st["accounting_role"] = "excluded_invalid"
            st["effective_cny_cents"] = 0
            st["rule_trace"].append(
                _trace_step(
                    "R1",
                    "失效/关闭或0元授权剔除",
                    f"状态为「{status or '中性'}」或金额为 0 元授权记录，未发生实际资金净支出，已自动剔除。",
                )
            )

    # --- R2: Internal Transfers & Repayments ---
    for tx_id, tx in tx_by_id.items():
        st = states[tx_id]
        if st["accounting_role"] == "excluded_invalid":
            continue
        product = str(tx["raw_payload"].get("product", ""))
        combined = " ".join([tx["tx_type"], tx["raw_merchant"], product, tx["raw_remark"]])
        if any(kw in combined for kw in _INTERNAL_TRANSFER_KEYWORDS):
            st["accounting_role"] = "excluded_internal"
            st["effective_cny_cents"] = 0
            st["rule_trace"].append(
                _trace_step(
                    "R2",
                    "内部流转/还债去重",
                    f"识别为「{tx['tx_type'] or tx['raw_merchant']}」内部资金流转或还信用卡/花呗，原消费已在下单刷卡时计入，已自动剔除。",
                )
            )

    # --- R3: Cross-Channel Bind-Card Duplicate Detection ---
    wallet_candidates = [
        tx
        for tx_id, tx in tx_by_id.items()
        if tx["channel"] in ("wechat", "alipay")
        and tx["direction"] == "expense"
        and states[tx_id]["accounting_role"] == "net_expense"
        and _wallet_uses_bank_card(tx["payment_method"])
    ]
    bank_candidates = [
        tx
        for tx_id, tx in tx_by_id.items()
        if tx["channel"] == "bank_csv"
        and tx["direction"] == "expense"
        and states[tx_id]["accounting_role"] == "net_expense"
        and _bank_implied_channel(tx["raw_merchant"]) != ""
    ]

    matched_wallet_ids: set[int] = set()
    matched_bank_ids: set[int] = set()

    def _window_match(wallet_tx: dict[str, Any], bank_tx: dict[str, Any]) -> bool:
        w_dt = _parse_dt(wallet_tx["tx_time"])
        b_tx_dt = _parse_dt(bank_tx["tx_time"])
        b_post_dt = _parse_dt(bank_tx["post_time"])
        product = str(wallet_tx["raw_payload"].get("product", ""))
        max_days = 4 if any(k in (wallet_tx["raw_merchant"] + product) for k in _TRANSIT_KEYWORDS) else 3
        low = w_dt - timedelta(days=1, hours=23, minutes=59, seconds=59)
        high = w_dt + timedelta(days=max_days, hours=23, minutes=59, seconds=59)
        return (low <= b_tx_dt <= high) or (low <= b_post_dt <= high)

    # Pass 1: High-confidence exact amount + channel + optional card4 match
    for bank_tx in bank_candidates:
        if bank_tx["id"] in matched_bank_ids:
            continue
        implied = _bank_implied_channel(bank_tx["raw_merchant"])
        bank_card4 = str(bank_tx["raw_payload"].get("card_last4") or _extract_card_last4(bank_tx["account_label"]))
        bank_cents = states[bank_tx["id"]]["effective_cny_base_cents"]

        best_wallet: dict[str, Any] | None = None
        best_score = -1
        for w_tx in wallet_candidates:
            if w_tx["id"] in matched_wallet_ids or w_tx["channel"] != implied:
                continue
            w_card4 = _extract_card_last4(w_tx["payment_method"])
            if w_card4 and bank_card4 and w_card4 != bank_card4:
                continue
            if not _window_match(w_tx, bank_tx):
                continue
            w_cents = states[w_tx["id"]]["effective_cny_base_cents"]
            if w_cents != bank_cents:
                continue
            score = 10
            if _merchants_similar(w_tx["norm_merchant"], bank_tx["norm_merchant"]):
                score += 5
            if w_card4 and bank_card4 and w_card4 == bank_card4:
                score += 3
            if score > best_score:
                best_score = score
                best_wallet = w_tx

        if best_wallet is not None:
            matched_wallet_ids.add(best_wallet["id"])
            matched_bank_ids.add(bank_tx["id"])
            link_key = f"cross_channel_dup:{best_wallet['fingerprint']}:{bank_tx['fingerprint']}"
            reason = (
                f"银行入账「{bank_tx['raw_merchant']}」(¥{bank_cents / 100:.2f}) 与"
                f"{'微信' if best_wallet['channel'] == 'wechat' else '支付宝'}消费「{best_wallet['raw_merchant']}」"
                f"金额完全一致且付款卡号/通道线索吻合，属于同一笔绑卡消费重复记账。"
            )
            links.append(
                {
                    "link_key": link_key,
                    "link_type": "cross_channel_dup",
                    "primary_tx_id": best_wallet["id"],
                    "secondary_tx_id": bank_tx["id"],
                    "offset_cny_cents": bank_cents,
                    "confidence": "high",
                    "rule_id": "R3",
                    "reason_text": reason,
                }
            )
            override = overrides.get(link_key)
            b_st = states[bank_tx["id"]]
            w_st = states[best_wallet["id"]]
            if override and override["decision"] == "reject":
                b_st["rule_trace"].append(
                    _trace_step("R3", "人工否决跨渠道重复", "系统曾疑似与钱包绑卡消费重复，但你已选择保留此笔银行记录。")
                )
            else:
                b_st["accounting_role"] = "excluded_dup"
                b_st["effective_cny_cents"] = 0
                b_st["rule_trace"].append(_trace_step("R3", "跨渠道绑卡重复已自动剔除", reason))
                w_st["rule_trace"].append(
                    _trace_step("R3", "保留为主消费记录", f"已关联并剔除银行卡侧重复记录「{bank_tx['raw_merchant']}」。")
                )

    # Pass 2: Medium-confidence promo/small-diff cross-channel candidates (pending review)
    for bank_tx in bank_candidates:
        if bank_tx["id"] in matched_bank_ids:
            continue
        implied = _bank_implied_channel(bank_tx["raw_merchant"])
        bank_card4 = str(bank_tx["raw_payload"].get("card_last4") or _extract_card_last4(bank_tx["account_label"]))
        bank_cents = states[bank_tx["id"]]["effective_cny_base_cents"]

        best_wallet = None
        for w_tx in wallet_candidates:
            if w_tx["id"] in matched_wallet_ids or w_tx["channel"] != implied:
                continue
            w_card4 = _extract_card_last4(w_tx["payment_method"])
            if w_card4 and bank_card4 and w_card4 != bank_card4:
                continue
            if not _window_match(w_tx, bank_tx):
                continue
            if not _merchants_similar(w_tx["norm_merchant"], bank_tx["norm_merchant"]):
                continue
            w_cents = states[w_tx["id"]]["effective_cny_base_cents"]
            diff = abs(w_cents - bank_cents)
            if 0 < diff <= 500:
                best_wallet = w_tx
                break

        if best_wallet is not None:
            matched_wallet_ids.add(best_wallet["id"])
            matched_bank_ids.add(bank_tx["id"])
            w_cents = states[best_wallet["id"]]["effective_cny_base_cents"]
            diff = abs(w_cents - bank_cents)
            link_key = f"cross_channel_dup:{best_wallet['fingerprint']}:{bank_tx['fingerprint']}"
            reason = (
                f"银行入账「{bank_tx['raw_merchant']}」(¥{bank_cents / 100:.2f}) 与"
                f"{'微信' if best_wallet['channel'] == 'wechat' else '支付宝'}消费「{best_wallet['raw_merchant']}」(¥{w_cents / 100:.2f})"
                f"商户及卡号匹配，相差 ¥{diff / 100:.2f}（疑似银行立减优惠），请确认是否剔除银行侧重复记录。"
            )
            links.append(
                {
                    "link_key": link_key,
                    "link_type": "cross_channel_dup",
                    "primary_tx_id": best_wallet["id"],
                    "secondary_tx_id": bank_tx["id"],
                    "offset_cny_cents": bank_cents,
                    "confidence": "medium",
                    "rule_id": "R3",
                    "reason_text": reason,
                }
            )
            override = overrides.get(link_key)
            b_st = states[bank_tx["id"]]
            if override and override["decision"] == "confirm":
                b_st["accounting_role"] = "excluded_dup"
                b_st["effective_cny_cents"] = 0
                b_st["is_pending_review"] = False
                b_st["rule_trace"].append(_trace_step("R3", "已确认剔除微差额跨渠道重复", reason))
            elif override and override["decision"] == "reject":
                b_st["is_pending_review"] = False
                b_st["rule_trace"].append(_trace_step("R3", "人工否决重复，保留独立支出", reason))
            else:
                b_st["is_pending_review"] = True
                b_st["rule_trace"].append(_trace_step("R3", "疑似微差额跨渠道重复（待复核）", reason))

    # --- R4: Full & Partial Refund Offset (with Anti-Double-Refund Guard) ---
    refunded_cents_by_exp: dict[int, int] = {}
    refund_rows = [
        tx
        for tx_id, tx in tx_by_id.items()
        if tx["direction"] == "income"
        and states[tx_id]["accounting_role"] == "net_income"
        and (
            "退款" in tx["tx_type"]
            or "退款" in tx["raw_merchant"]
            or "退款" in str(tx["raw_payload"].get("product", ""))
            or "退款" in tx["raw_status"]
        )
    ]

    expense_rows = [
        tx
        for tx_id, tx in tx_by_id.items()
        if tx["direction"] == "expense"
        and states[tx_id]["accounting_role"] in ("net_expense", "prepaid_transit")
    ]

    for ref_tx in refund_rows:
        ref_dt = _parse_dt(ref_tx["tx_time"])
        ref_cents = states[ref_tx["id"]]["effective_cny_base_cents"]
        ref_merchant_order = str(ref_tx["raw_payload"].get("merchant_order_id", "")).strip()
        ref_remark = str(ref_tx["raw_remark"])

        candidates: list[tuple[int, dict[str, Any]]] = []
        for exp_tx in expense_rows:
            if exp_tx["channel"] != ref_tx["channel"]:
                continue
            exp_dt = _parse_dt(exp_tx["tx_time"])
            if exp_dt > ref_dt or (ref_dt - exp_dt) > timedelta(days=30):
                continue
            exp_base = states[exp_tx["id"]]["effective_cny_base_cents"]
            already_refunded = refunded_cents_by_exp.get(exp_tx["id"], 0)
            if already_refunded >= exp_base:
                continue

            exp_ext_id = exp_tx["external_tx_id"]
            exp_m_order = str(exp_tx["raw_payload"].get("merchant_order_id", "")).strip()

            score = 0
            if exp_ext_id and exp_ext_id in ref_remark:
                score = 100
            elif exp_m_order and ref_merchant_order and (
                exp_m_order == ref_merchant_order or ref_merchant_order.startswith(exp_m_order)
            ):
                score = 90
            elif _merchants_similar(exp_tx["norm_merchant"], ref_tx["norm_merchant"]):
                score = 50
                if (exp_base - already_refunded) >= ref_cents:
                    score += 10

            if score >= 50:
                candidates.append((score, exp_tx))

        if not candidates:
            continue

        candidates.sort(key=lambda pair: (pair[0], pair[1]["tx_time"]), reverse=True)
        top_score, orig_tx = candidates[0]
        is_ambiguous = len(candidates) > 1 and candidates[1][0] == top_score and top_score < 90

        orig_base = states[orig_tx["id"]]["effective_cny_base_cents"]
        already = refunded_cents_by_exp.get(orig_tx["id"], 0)
        actual_offset = min(ref_cents, orig_base - already)
        link_key = f"refund_offset:{orig_tx['fingerprint']}:{ref_tx['fingerprint']}"
        reason = (
            f"退款流水「{ref_tx['raw_merchant']}」(¥{ref_cents / 100:.2f}) 冲减原消费"
            f"「{orig_tx['raw_merchant']}」(¥{orig_base / 100:.2f})。"
        )
        links.append(
            {
                "link_key": link_key,
                "link_type": "refund_offset",
                "primary_tx_id": orig_tx["id"],
                "secondary_tx_id": ref_tx["id"],
                "offset_cny_cents": actual_offset,
                "confidence": "medium" if is_ambiguous else "high",
                "rule_id": "R4",
                "reason_text": reason,
            }
        )

        override = overrides.get(link_key)
        apply_offset = (not is_ambiguous and not (override and override["decision"] == "reject")) or (
            is_ambiguous and override and override["decision"] == "confirm"
        )

        if apply_offset and actual_offset > 0:
            refunded_cents_by_exp[orig_tx["id"]] = already + actual_offset
            o_st = states[orig_tx["id"]]
            r_st = states[ref_tx["id"]]
            o_st["effective_cny_cents"] = max(0, orig_base - refunded_cents_by_exp[orig_tx["id"]])
            if o_st["effective_cny_cents"] == 0:
                o_st["accounting_role"] = "excluded_refunded"
            o_st["rule_trace"].append(
                _trace_step(
                    "R4",
                    "退款冲减净支出",
                    f"已用退款 ¥{actual_offset / 100:.2f} 冲减原消费，剩余净支出 ¥{o_st['effective_cny_cents'] / 100:.2f}。",
                )
            )
            r_st["accounting_role"] = "excluded_refunded"
            r_st["effective_cny_cents"] = 0
            r_st["is_pending_review"] = False
            r_st["rule_trace"].append(_trace_step("R4", "退款流水已用于冲减原消费", reason))
        elif is_ambiguous and not (override and override["decision"] == "reject"):
            states[ref_tx["id"]]["is_pending_review"] = True
            states[ref_tx["id"]]["rule_trace"].append(_trace_step("R4", "疑似多笔同商户退款（待复核）", reason))

    # Anti-double-refund pass: check raw_status text on expenses (e.g. 已全额退款 / 已退款(￥80.00))
    for exp_tx in expense_rows:
        st = states[exp_tx["id"]]
        status = str(exp_tx["raw_status"])
        orig_base = st["effective_cny_base_cents"]
        already = refunded_cents_by_exp.get(exp_tx["id"], 0)
        implied_refund = 0
        if "已全额退款" in status:
            implied_refund = orig_base
        else:
            m = _PARTIAL_REFUND_STATUS_RE.search(status)
            if m:
                implied_refund = parse_amount_to_cents(m.group(1))

        if implied_refund > 0:
            if already >= implied_refund:
                st["rule_trace"].append(
                    _trace_step(
                        "R4",
                        "防双重冲减保护已触发",
                        f"原单状态为「{status}」且同时存在独立退款流水，系统已合并去重，仅冲减一次 ¥{already / 100:.2f}。",
                    )
                )
            else:
                delta = min(implied_refund - already, orig_base - already)
                if delta > 0:
                    refunded_cents_by_exp[exp_tx["id"]] = already + delta
                    st["effective_cny_cents"] = max(0, orig_base - refunded_cents_by_exp[exp_tx["id"]])
                    if st["effective_cny_cents"] == 0:
                        st["accounting_role"] = "excluded_refunded"
                    st["rule_trace"].append(
                        _trace_step(
                            "R4",
                            "依据原单退款状态冲减",
                            f"原单状态「{status}」无对应独立退款行，按状态自动冲减 ¥{delta / 100:.2f}。",
                        )
                    )

    # --- R5: Transit Delayed Charges & Prepaid Transit ---
    for tx_id, tx in tx_by_id.items():
        st = states[tx_id]
        if st["accounting_role"] not in ("net_expense", "prepaid_transit"):
            continue
        product = str(tx["raw_payload"].get("product", ""))
        combined = " ".join([tx["raw_merchant"], product, tx["tx_type"], tx["raw_remark"]])
        if any(kw in combined for kw in _PREPAID_TRANSIT_KEYWORDS):
            st["accounting_role"] = "prepaid_transit"
            if st["category_source"] == "rule":
                st["category"] = "交通出行"
            if exclude_prepaid:
                st["effective_cny_cents"] = 0
                st["rule_trace"].append(
                    _trace_step(
                        "R5",
                        "交通/储值卡预充值（当前口径已剔除）",
                        "已开启「不计入交通卡预充值」口径，本次充值暂不计入净花销。",
                    )
                )
            else:
                st["rule_trace"].append(
                    _trace_step(
                        "R5",
                        "交通/储值卡预充值标记",
                        "识别为交通卡预充值，已打标并计入交通出行（若刷卡时另有逐笔明细，可在总览一键切换剔除）。",
                    )
                )
        elif any(kw in combined for kw in _TRANSIT_KEYWORDS):
            if st["category_source"] == "rule":
                st["category"] = "交通出行"
            if "延迟" in tx["raw_remark"] or "先乘后付" in product:
                st["rule_trace"].append(
                    _trace_step("R5", "乘车码延迟扣款归类", "识别为地铁/公交乘车码先乘后付延迟合并扣款，已正常归入交通出行。")
                )

    # --- R6: Friend AA Transfers (Strictly Conservative -> Pending Review) ---
    aa_income_candidates = [
        tx
        for tx_id, tx in tx_by_id.items()
        if tx["direction"] == "income"
        and states[tx_id]["accounting_role"] == "net_income"
        and any(k in (tx["tx_type"] + tx["raw_merchant"] + tx["raw_remark"]) for k in ("转账", "红包", "收款", *_AA_REMARK_KEYWORDS))
    ]
    aa_expense_pool = [
        tx
        for tx_id, tx in tx_by_id.items()
        if tx["direction"] == "expense"
        and states[tx_id]["accounting_role"] == "net_expense"
        and states[tx_id]["effective_cny_cents"] >= 5000
    ]

    for inc_tx in aa_income_candidates:
        inc_dt = _parse_dt(inc_tx["tx_time"])
        inc_cents = states[inc_tx["id"]]["effective_cny_base_cents"]
        if inc_cents <= 0:
            continue
        has_aa_remark = any(kw in inc_tx["raw_remark"].upper() for kw in _AA_REMARK_KEYWORDS)

        matched_exp: dict[str, Any] | None = None
        matched_split = 0
        for exp_tx in aa_expense_pool:
            exp_dt = _parse_dt(exp_tx["tx_time"])
            if exp_dt > inc_dt or (inc_dt - exp_dt) > timedelta(hours=48):
                continue
            exp_avail = states[exp_tx["id"]]["effective_cny_cents"]
            if exp_avail < inc_cents:
                continue
            exp_cat = states[exp_tx["id"]]["category"]
            if exp_cat not in (
                "餐饮与外卖",
                "食堂与团餐",
                "咖啡茶饮",
                "交通出行",
                "影音与会员",
                "网购与商超日用",
                "住房水电物业",
                "人情转账与红包",
                "其他消费",
            ) and not has_aa_remark:
                continue

            for k in range(2, 7):
                expected_share = exp_avail / k
                if abs(inc_cents - expected_share) <= 200:
                    matched_exp = exp_tx
                    matched_split = k
                    break
            if matched_exp is not None:
                break
            if has_aa_remark and inc_cents <= exp_avail:
                matched_exp = exp_tx
                break

        if matched_exp is None:
            continue

        exp_cents = states[matched_exp["id"]]["effective_cny_cents"]
        offset_cents = min(inc_cents, exp_cents)
        link_key = f"aa_offset:{matched_exp['fingerprint']}:{inc_tx['fingerprint']}"
        split_hint = f"（约 {matched_split} 人 AA 均摊）" if matched_split else ""
        reason = (
            f"{matched_exp['tx_time'][:16]} 你支付「{matched_exp['raw_merchant']}」¥{exp_cents / 100:.2f}，"
            f"随后收到「{inc_tx['raw_merchant']}」转账 ¥{inc_cents / 100:.2f}{split_hint}，"
            f"是否从该笔消费中冲减 ¥{offset_cents / 100:.2f}？"
        )
        links.append(
            {
                "link_key": link_key,
                "link_type": "aa_offset",
                "primary_tx_id": matched_exp["id"],
                "secondary_tx_id": inc_tx["id"],
                "offset_cny_cents": offset_cents,
                "confidence": "medium",
                "rule_id": "R6",
                "reason_text": reason,
            }
        )

        override = overrides.get(link_key)
        inc_st = states[inc_tx["id"]]
        exp_st = states[matched_exp["id"]]
        if override and override["decision"] == "confirm":
            exp_st["effective_cny_cents"] = max(0, exp_st["effective_cny_cents"] - offset_cents)
            exp_st["rule_trace"].append(
                _trace_step(
                    "R6",
                    "已确认好友 AA 冲减",
                    f"已冲减「{inc_tx['raw_merchant']}」转回的 ¥{offset_cents / 100:.2f}，你个人实际净支出 ¥{exp_st['effective_cny_cents'] / 100:.2f}。",
                )
            )
            inc_st["accounting_role"] = "excluded_internal"
            inc_st["effective_cny_cents"] = 0
            inc_st["is_pending_review"] = False
            inc_st["rule_trace"].append(_trace_step("R6", "AA 收款已冲减原支出", reason))
        elif override and override["decision"] == "reject":
            inc_st["is_pending_review"] = False
            inc_st["rule_trace"].append(_trace_step("R6", "已否决 AA 冲减，保留原账目", reason))
        else:
            inc_st["is_pending_review"] = True
            inc_st["rule_trace"].append(_trace_step("R6", "疑似好友 AA 拼单转账（待复核）", reason))

    # --- U1/U2: User Explicit Flags (non_expense / fixed_large) ---
    for tx_id, tx in tx_by_id.items():
        flag_ov = overrides.get(f"tx_flag:{tx['fingerprint']}")
        if flag_ov is None:
            continue
        flag_val = str(flag_ov["decision"])
        st = states[tx_id]
        if flag_val == "non_expense":
            st["user_flag"] = "non_expense"
            st["accounting_role"] = "excluded_user"
            st["effective_cny_cents"] = 0
            st["is_pending_review"] = False
            st["rule_trace"].append(
                _trace_step(
                    "U1",
                    "已标记为非消费支出",
                    "你已将此笔标记为非消费（如亲友转账/理财/垫付报销），已从真实净花销剔除。",
                )
            )
        elif flag_val == "fixed_large":
            st["user_flag"] = "fixed_large"
            if st["accounting_role"] in ("net_expense", "prepaid_transit"):
                st["accounting_role"] = "fixed_large"
                if exclude_fixed_large:
                    st["effective_cny_cents"] = 0
                    st["rule_trace"].append(
                        _trace_step(
                            "U2",
                            "固定大额支出（当前口径已剔除）",
                            "已开启「不计入固定大额（如房租）」口径，暂不计入日常净花销。",
                        )
                    )
                else:
                    st["rule_trace"].append(
                        _trace_step(
                            "U2",
                            "已标记为固定大额支出",
                            "已标记为固定大额（如房租），可在总览一键切换是否计入日常净花销。",
                        )
                    )
        elif flag_val == "force_expense" and tx["direction"] == "expense":
            st["user_flag"] = "force_expense"
            st["accounting_role"] = "net_expense"
            st["effective_cny_cents"] = st["effective_cny_base_cents"]
            st["is_pending_review"] = False
            st["rule_trace"].append(
                _trace_step(
                    "U3",
                    "人工恢复计入净支出",
                    "你已将此笔强制恢复为有效净支出，覆盖系统自动剔除判定。",
                )
            )

    repo.replace_reconcile_results(links=links, states=list(states.values()))
    sub_count = recompute_subscriptions(repo)
    pending_count = sum(1 for st in states.values() if st["is_pending_review"])
    return {
        "total_transactions": len(states),
        "link_count": len(links),
        "pending_review_count": pending_count,
        "subscription_count": sub_count,
    }
