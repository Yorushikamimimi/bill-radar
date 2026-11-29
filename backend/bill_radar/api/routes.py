"""FastAPI REST API routes for bill-radar."""

from __future__ import annotations

import csv
import io
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from bill_radar.config import FIXTURES_DIR
from bill_radar.db.repository import LedgerRepository
from bill_radar.engine import local_llm
from bill_radar.engine.ai_suggest import generate_suggestions, pending_with_stats
from bill_radar.engine.display import extract_display_info
from bill_radar.engine.pipeline import recompute_ledger
from bill_radar.export.reporter import (
    compute_overview_data,
    export_cleaned_csv,
    export_markdown_report,
)
from bill_radar.parsers.base import (
    CsvMappingRequiredError,
    UnsupportedBillFormatError,
    ZipPasswordRequiredError,
    decode_text_auto,
    parse_file_bytes,
)
from bill_radar.parsers.downloads_scanner import (
    read_safe_download_file,
    scan_downloads_dir,
)
from bill_radar.rules.loader import get_canonical_categories, load_fx_rates_table

router = APIRouter(prefix="/api")


def _get_repo(request: Request) -> LedgerRepository:
    return request.app.state.repo


def _get_downloads_dir(request: Request) -> Path:
    return getattr(request.app.state, "downloads_dir", Path.home() / "Downloads")


class ReviewDecisionRequest(BaseModel):
    link_key: str
    decision: str = Field(pattern="^(confirm|reject)$")


class PrepaidSettingRequest(BaseModel):
    exclude_prepaid_transit: bool


class FixedLargeSettingRequest(BaseModel):
    exclude_fixed_large: bool


class FxRateOverrideRequest(BaseModel):
    currency: str = Field(min_length=3, max_length=6)
    month: str = Field(min_length=4, max_length=10)
    rate: str


class SubscriptionStatusRequest(BaseModel):
    status: str = Field(pattern="^(active|cancelled|ignored)$")


class CreateCategoryRequest(BaseModel):
    name: str = Field(min_length=1, max_length=24)


class ClassifyTransactionRequest(BaseModel):
    category: str = Field(min_length=1)
    remember_merchant: bool = False
    remember_scope: str = Field(default="auto", pattern="^(auto|merchant|sub_merchant)$")


class ClassifyMerchantRequest(BaseModel):
    norm_merchant: str = Field(min_length=1)
    category: str = Field(min_length=1)


class KeywordRuleRequest(BaseModel):
    keyword: str = Field(min_length=1, max_length=32)
    category: str = Field(min_length=1)


class FlagTransactionRequest(BaseModel):
    flag: str = Field(pattern="^(normal|non_expense|fixed_large|force_expense)$")


class BudgetUpsertRequest(BaseModel):
    category: str = Field(min_length=1)
    monthly_limit_cents: int = Field(gt=0)


class ImportFromDownloadsRequest(BaseModel):
    file_names: list[str] = Field(min_length=1)
    zip_passwords: dict[str, str] = Field(default_factory=dict)
    csv_mapping: dict[str, Any] | None = None
    save_template_name: str = ""


def _get_all_categories(repo: LedgerRepository) -> tuple[list[str], list[str], list[str]]:
    builtin = get_canonical_categories()
    custom = [c for c in repo.get_custom_category_names() if c not in builtin]
    combined = [c for c in builtin if c != "其他消费"] + custom + ["其他消费"]
    return combined, builtin, custom


def _validate_category_or_400(repo: LedgerRepository, category: str) -> str:
    cleaned = category.strip()
    combined, _, _ = _get_all_categories(repo)
    if cleaned not in set(combined):
        raise HTTPException(status_code=400, detail=f"无效分类：{cleaned}")
    return cleaned


def _parse_and_ingest_blobs(
    repo: LedgerRepository,
    *,
    blobs: list[tuple[str, bytes]],
    passwords_map: dict[str, str],
    mapping_obj: dict[str, Any] | None,
    save_template_name: str,
) -> dict[str, Any]:
    saved_templates = repo.list_csv_templates()
    manual_rates = repo.get_manual_fx_rates()

    imported: list[dict[str, Any]] = []
    needs_password: list[dict[str, Any]] = []
    needs_csv_mapping: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    for fname, content in blobs:
        try:
            parsed_results = parse_file_bytes(
                file_name=fname,
                content=content,
                zip_passwords=passwords_map,
                csv_mapping=mapping_obj,
                saved_templates=saved_templates,
                manual_rates=manual_rates,
            )
        except ZipPasswordRequiredError as exc:
            needs_password.append(
                {
                    "file_name": exc.file_name,
                    "reason": exc.reason,
                    "message": str(exc),
                }
            )
            continue
        except CsvMappingRequiredError as exc:
            needs_csv_mapping.append(
                {
                    "file_name": exc.file_name,
                    "headers": exc.headers,
                    "sample_rows": exc.sample_rows,
                }
            )
            continue
        except UnsupportedBillFormatError as exc:
            errors.append({"file_name": fname, "message": str(exc)})
            continue

        if mapping_obj and save_template_name.strip() and parsed_results:
            decoded = decode_text_auto(content) if content else ""
            header_rows = list(csv.reader(io.StringIO(decoded)))
            first_row = next((r for r in header_rows if any(c.strip() for c in r)), [])
            if first_row:
                headers = [h.strip() for h in first_row]
                repo.save_csv_template(
                    name=save_template_name.strip(),
                    headers=headers,
                    mapping=mapping_obj,
                )
                saved_templates = repo.list_csv_templates()

        for res in parsed_results:
            batch_summary = repo.insert_batch_and_transactions(
                file_name=res.file_name,
                file_sha256=res.file_sha256,
                channel=res.channel,
                transactions=res.transactions,
            )
            imported.append(batch_summary)

    recompute_summary = recompute_ledger(repo) if imported else None
    return {
        "imported": imported,
        "needs_password": needs_password,
        "needs_csv_mapping": needs_csv_mapping,
        "errors": errors,
        "recompute": recompute_summary,
    }


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "mode": "offline-local-only"}


@router.get("/categories")
def list_categories(request: Request) -> dict[str, Any]:
    combined, builtin, custom = _get_all_categories(_get_repo(request))
    return {
        "categories": combined,
        "builtin_categories": builtin,
        "custom_categories": custom,
        "fallback": "其他消费",
    }


@router.post("/categories")
def create_category(request: Request, body: CreateCategoryRequest) -> dict[str, Any]:
    repo = _get_repo(request)
    name = body.name.strip()
    if not name or len(name) > 24:
        raise HTTPException(status_code=400, detail="分类名称长度需在 1～24 个字符之间")
    if name.lower() == "all" or "/" in name or "\n" in name or "\r" in name:
        raise HTTPException(status_code=400, detail="分类名称不能包含斜杠、换行或保留字 all")

    builtin = get_canonical_categories()
    if name in builtin:
        raise HTTPException(status_code=400, detail=f"「{name}」已是系统内置分类")

    _, created = repo.add_custom_category(name)
    combined, builtin, custom = _get_all_categories(repo)
    return {
        "status": "created" if created else "exists",
        "name": name,
        "categories": combined,
        "builtin_categories": builtin,
        "custom_categories": custom,
    }


@router.delete("/categories/{name}")
def delete_category(request: Request, name: str) -> dict[str, Any]:
    repo = _get_repo(request)
    cleaned = name.strip()
    if cleaned in get_canonical_categories():
        raise HTTPException(status_code=400, detail="系统内置分类不可删除")
    deleted = repo.delete_custom_category(cleaned)
    if not deleted:
        raise HTTPException(status_code=404, detail="自定义分类不存在")
    summary = recompute_ledger(repo)
    return {"deleted": True, "recompute": summary}


@router.post("/imports")
async def import_bills(
    request: Request,
    files: list[UploadFile] = File(...),
    zip_passwords: str = Form("{}"),
    csv_mapping: str = Form(""),
    save_template_name: str = Form(""),
) -> dict[str, Any]:
    repo = _get_repo(request)
    try:
        passwords_map: dict[str, str] = json.loads(zip_passwords) if zip_passwords.strip() else {}
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="zip_passwords JSON 格式无效") from exc

    mapping_obj: dict[str, Any] | None = None
    if csv_mapping.strip():
        try:
            mapping_obj = json.loads(csv_mapping)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="csv_mapping JSON 格式无效") from exc

    blobs: list[tuple[str, bytes]] = []
    for upload in files:
        fname = upload.filename or "uploaded_file"
        content = await upload.read()
        blobs.append((fname, content))

    return _parse_and_ingest_blobs(
        repo,
        blobs=blobs,
        passwords_map=passwords_map,
        mapping_obj=mapping_obj,
        save_template_name=save_template_name,
    )


@router.get("/downloads/scan")
def scan_local_downloads(request: Request, show_all: bool = False) -> dict[str, Any]:
    dl_dir = _get_downloads_dir(request)
    return {
        "downloads_dir": str(dl_dir),
        "files": scan_downloads_dir(dl_dir, show_all=show_all),
    }


@router.post("/imports/from-downloads")
def import_from_downloads(request: Request, body: ImportFromDownloadsRequest) -> dict[str, Any]:
    repo = _get_repo(request)
    dl_dir = _get_downloads_dir(request)
    blobs: list[tuple[str, bytes]] = []
    for fname in body.file_names:
        try:
            content = read_safe_download_file(dl_dir, fname)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        blobs.append((fname, content))

    return _parse_and_ingest_blobs(
        repo,
        blobs=blobs,
        passwords_map=body.zip_passwords,
        mapping_obj=body.csv_mapping,
        save_template_name=body.save_template_name,
    )


@router.post("/demo/load-fixtures")
def load_synthetic_demo_fixtures(request: Request) -> dict[str, Any]:
    """Load the 5 deterministic synthetic fixtures (no real user data) for instant exploration."""
    repo = _get_repo(request)
    golden_path = FIXTURES_DIR / "golden_truth.json"
    if not golden_path.exists():
        raise HTTPException(status_code=404, detail="未找到合成测试样本目录")
    golden = json.loads(golden_path.read_text(encoding="utf-8"))
    manual_rates = repo.get_manual_fx_rates()
    imported: list[dict[str, Any]] = []

    for fname in golden["files"]:
        fpath = FIXTURES_DIR / fname
        for res in parse_file_bytes(
            file_name=fname,
            content=fpath.read_bytes(),
            zip_passwords={fname: golden["zip_password"]},
            manual_rates=manual_rates,
        ):
            imported.append(
                repo.insert_batch_and_transactions(
                    file_name=res.file_name,
                    file_sha256=res.file_sha256,
                    channel=res.channel,
                    transactions=res.transactions,
                )
            )
    recompute_summary = recompute_ledger(repo)
    return {"imported": imported, "recompute": recompute_summary}


@router.post("/ledger/reset")
def reset_ledger(request: Request) -> dict[str, str]:
    repo = _get_repo(request)
    repo.reset_ledger()
    return {"status": "reset"}


@router.get("/batches")
def list_batches(request: Request) -> list[dict[str, Any]]:
    return _get_repo(request).list_import_batches()


@router.get("/csv-templates")
def list_csv_templates(request: Request) -> list[dict[str, Any]]:
    return _get_repo(request).list_csv_templates()


@router.delete("/csv-templates/{template_id}")
def delete_csv_template(request: Request, template_id: int) -> dict[str, bool]:
    deleted = _get_repo(request).delete_csv_template(template_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="模板不存在")
    return {"deleted": True}


@router.get("/months")
def list_months(request: Request) -> list[str]:
    return _get_repo(request).list_months()


@router.get("/overview")
def get_overview(
    request: Request,
    month: str = "all",
    large_threshold_cents: int = 30000,
) -> dict[str, Any]:
    return compute_overview_data(
        _get_repo(request),
        month=month,
        large_threshold_cents=max(0, large_threshold_cents),
    )


@router.get("/reviews")
def list_reviews(request: Request) -> dict[str, Any]:
    repo = _get_repo(request)
    links = repo.list_reconcile_links()
    overrides = repo.get_all_overrides()
    tx_map = {t["id"]: t for t in repo.list_joined_transactions()}

    pending_items: list[dict[str, Any]] = []
    resolved_items: list[dict[str, Any]] = []

    for lnk in links:
        if lnk["confidence"] != "medium":
            continue
        p_tx = tx_map.get(lnk["primary_tx_id"])
        s_tx = tx_map.get(lnk["secondary_tx_id"])
        ov = overrides.get(lnk["link_key"])
        entry = {
            **lnk,
            "decision": ov["decision"] if ov else None,
            "primary_tx": p_tx,
            "secondary_tx": s_tx,
        }
        if ov is None:
            pending_items.append(entry)
        else:
            resolved_items.append(entry)

    return {"pending": pending_items, "resolved": resolved_items}


@router.post("/reviews/decide")
def decide_review(request: Request, body: ReviewDecisionRequest) -> dict[str, Any]:
    repo = _get_repo(request)
    repo.upsert_override(
        target_type="link",
        target_key=body.link_key,
        decision=body.decision,
    )
    summary = recompute_ledger(repo)
    return {"status": "ok", "recompute": summary}


@router.post("/settings/prepaid-transit")
def set_prepaid_transit(request: Request, body: PrepaidSettingRequest) -> dict[str, Any]:
    repo = _get_repo(request)
    repo.upsert_override(
        target_type="setting",
        target_key="exclude_prepaid_transit",
        decision="on" if body.exclude_prepaid_transit else "off",
    )
    summary = recompute_ledger(repo)
    return {"status": "ok", "exclude_prepaid_transit": body.exclude_prepaid_transit, "recompute": summary}


@router.post("/settings/fixed-large")
def set_fixed_large_setting(request: Request, body: FixedLargeSettingRequest) -> dict[str, Any]:
    repo = _get_repo(request)
    repo.upsert_override(
        target_type="setting",
        target_key="exclude_fixed_large",
        decision="on" if body.exclude_fixed_large else "off",
    )
    summary = recompute_ledger(repo)
    return {"status": "ok", "exclude_fixed_large": body.exclude_fixed_large, "recompute": summary}


@router.post("/transactions/{tx_id}/classify")
def classify_transaction(
    request: Request, tx_id: int, body: ClassifyTransactionRequest
) -> dict[str, Any]:
    repo = _get_repo(request)
    tx = repo.get_raw_transaction(tx_id)
    if tx is None:
        raise HTTPException(status_code=404, detail="交易记录不存在")
    category = _validate_category_or_400(repo, body.category)
    repo.upsert_override(
        target_type="tx_cat",
        target_key=f"tx_cat:{tx['fingerprint']}",
        decision=category,
    )
    if body.remember_merchant:
        payload = json.loads(tx.get("raw_payload_json") or "{}")
        disp = extract_display_info(
            str(tx["raw_merchant"]),
            str(tx["norm_merchant"]),
            str(payload.get("product", "")),
        )
        if body.remember_scope == "sub_merchant":
            if disp["sub_merchant_key"]:
                repo.upsert_merchant_category_rule(str(disp["sub_merchant_key"]), category)
        elif body.remember_scope == "auto" and disp["is_aggregator"]:
            if disp["sub_merchant_key"]:
                repo.upsert_merchant_category_rule(str(disp["sub_merchant_key"]), category)
        elif tx["norm_merchant"]:
            repo.upsert_merchant_category_rule(str(tx["norm_merchant"]), category)
    summary = recompute_ledger(repo)
    return {"status": "ok", "category": category, "recompute": summary}


@router.delete("/transactions/{tx_id}/classify")
def clear_transaction_classification(request: Request, tx_id: int) -> dict[str, Any]:
    repo = _get_repo(request)
    tx = repo.get_raw_transaction(tx_id)
    if tx is None:
        raise HTTPException(status_code=404, detail="交易记录不存在")
    repo.delete_override(f"tx_cat:{tx['fingerprint']}")
    summary = recompute_ledger(repo)
    return {"status": "ok", "recompute": summary}


@router.get("/keyword-rules")
def list_keyword_rules(request: Request) -> list[dict[str, Any]]:
    return _get_repo(request).list_keyword_category_rules()


@router.post("/keyword-rules")
def upsert_keyword_rule(request: Request, body: KeywordRuleRequest) -> dict[str, Any]:
    repo = _get_repo(request)
    kw = body.keyword.strip()
    if not kw or len(kw) > 32:
        raise HTTPException(status_code=400, detail="关键词长度需在 1～32 个字符之间")
    category = _validate_category_or_400(repo, body.category)
    rule_id = repo.upsert_keyword_category_rule(kw, category)
    summary = recompute_ledger(repo)
    return {
        "status": "ok",
        "rule_id": rule_id,
        "keyword": kw,
        "category": category,
        "recompute": summary,
    }


@router.delete("/keyword-rules/{rule_id}")
def delete_keyword_rule(request: Request, rule_id: int) -> dict[str, Any]:
    repo = _get_repo(request)
    deleted = repo.delete_keyword_category_rule(rule_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="关键词规则不存在")
    summary = recompute_ledger(repo)
    return {"deleted": True, "recompute": summary}


@router.post("/merchants/classify")
def classify_merchant(request: Request, body: ClassifyMerchantRequest) -> dict[str, Any]:
    repo = _get_repo(request)
    norm_m = body.norm_merchant.strip()
    if not norm_m:
        raise HTTPException(status_code=400, detail="商户名称不能为空")
    category = _validate_category_or_400(repo, body.category)
    rule_id = repo.upsert_merchant_category_rule(norm_m, category)
    summary = recompute_ledger(repo)
    return {"status": "ok", "rule_id": rule_id, "category": category, "recompute": summary}


@router.get("/merchant-rules")
def list_merchant_rules(request: Request) -> list[dict[str, Any]]:
    return _get_repo(request).list_merchant_category_rules()


@router.delete("/merchant-rules/{rule_id}")
def delete_merchant_rule(request: Request, rule_id: int) -> dict[str, Any]:
    repo = _get_repo(request)
    deleted = repo.delete_merchant_category_rule(rule_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="商户记忆规则不存在")
    summary = recompute_ledger(repo)
    return {"deleted": True, "recompute": summary}


@router.post("/transactions/{tx_id}/flag")
def flag_transaction(
    request: Request, tx_id: int, body: FlagTransactionRequest
) -> dict[str, Any]:
    repo = _get_repo(request)
    tx = repo.get_raw_transaction(tx_id)
    if tx is None:
        raise HTTPException(status_code=404, detail="交易记录不存在")
    key = f"tx_flag:{tx['fingerprint']}"
    if body.flag == "normal":
        repo.delete_override(key)
    else:
        repo.upsert_override(target_type="tx_flag", target_key=key, decision=body.flag)
    summary = recompute_ledger(repo)
    return {"status": "ok", "flag": body.flag, "recompute": summary}


@router.get("/budgets")
def list_budgets(request: Request) -> list[dict[str, Any]]:
    return _get_repo(request).list_category_budgets()


@router.post("/budgets")
def upsert_budget(request: Request, body: BudgetUpsertRequest) -> dict[str, Any]:
    repo = _get_repo(request)
    category = _validate_category_or_400(repo, body.category)
    repo.upsert_category_budget(category, body.monthly_limit_cents)
    return {"status": "ok", "category": category, "monthly_limit_cents": body.monthly_limit_cents}


@router.delete("/budgets/{category}")
def delete_budget(request: Request, category: str) -> dict[str, bool]:
    deleted = _get_repo(request).delete_category_budget(category)
    if not deleted:
        raise HTTPException(status_code=404, detail="该分类未设置预算")
    return {"deleted": True}


@router.get("/fx-rates")
def get_fx_rates(request: Request) -> dict[str, Any]:
    repo = _get_repo(request)
    static_table = load_fx_rates_table()
    manual = repo.get_manual_fx_rates()
    txs = repo.list_joined_transactions()
    used_pairs = sorted(
        {
            (t["orig_currency"], t["tx_time"][:7])
            for t in txs
            if t["orig_currency"] != "CNY" and t["effective_fx_source"] != "native"
        }
    )
    active_entries = []
    for cur, month in used_pairs:
        key = f"{cur}:{month}"
        if key in manual:
            rate, source = manual[key], "manual"
        elif f"{cur}:default" in manual:
            rate, source = manual[f"{cur}:default"], "manual"
        else:
            rate = static_table.get(cur, {}).get(month) or static_table.get(cur, {}).get("default") or "1.0"
            source = "static_table"
        active_entries.append(
            {"currency": cur, "month": month, "rate": rate, "source": source}
        )
    return {
        "active_entries": active_entries,
        "manual_overrides": manual,
        "static_table": static_table,
    }


@router.post("/fx-rates")
def set_fx_rate(request: Request, body: FxRateOverrideRequest) -> dict[str, Any]:
    repo = _get_repo(request)
    try:
        dec = Decimal(body.rate.strip())
    except InvalidOperation as exc:
        raise HTTPException(status_code=400, detail="汇率必须是有效数字") from exc
    if dec <= 0:
        raise HTTPException(status_code=400, detail="汇率必须大于 0")

    cur = body.currency.upper().strip()
    month = body.month.strip()
    repo.upsert_override(
        target_type="fx",
        target_key=f"{cur}:{month}",
        decision="set",
        payload={"rate": str(dec)},
    )
    summary = recompute_ledger(repo)
    return {"status": "ok", "currency": cur, "month": month, "rate": str(dec), "recompute": summary}


@router.get("/subscriptions")
def list_subscriptions(request: Request) -> list[dict[str, Any]]:
    return _get_repo(request).list_subscriptions()


@router.post("/subscriptions/{sub_id}/status")
def set_subscription_status(
    request: Request, sub_id: int, body: SubscriptionStatusRequest
) -> dict[str, Any]:
    repo = _get_repo(request)
    sub = repo.get_subscription(sub_id)
    if sub is None:
        raise HTTPException(status_code=404, detail="订阅项不存在")
    payload: dict[str, Any] = {}
    if body.status == "cancelled":
        payload["cancelled_after_date"] = sub["last_charge_date"]
    repo.upsert_override(
        target_type="subscription",
        target_key=f"sub:{sub['sub_key']}",
        decision=body.status,
        payload=payload,
    )
    summary = recompute_ledger(repo)
    return {"status": "ok", "sub_id": sub_id, "new_status": body.status, "recompute": summary}


@router.get("/transactions")
def list_transactions(
    request: Request,
    month: str = "all",
    channel: str = "all",
    role: str = "all",
    category: str = "all",
    merchant: str = "",
    sort: str = "time_desc",
    min_cents: int = 0,
    q: str = "",
) -> list[dict[str, Any]]:
    repo = _get_repo(request)
    txs = repo.list_joined_transactions(month=month)
    links = repo.list_reconcile_links()
    merchant_rule_id_by_key = {
        str(r["norm_merchant"]): int(r["id"]) for r in repo.list_merchant_category_rules()
    }

    links_by_tx: dict[int, list[dict[str, Any]]] = {}
    for lnk in links:
        links_by_tx.setdefault(lnk["primary_tx_id"], []).append(lnk)
        links_by_tx.setdefault(lnk["secondary_tx_id"], []).append(lnk)

    needle = q.strip().lower()
    target_merchant = merchant.strip()
    filtered: list[dict[str, Any]] = []
    for tx in txs:
        if channel != "all" and tx["channel"] != channel:
            continue
        if role == "excluded":
            if not str(tx["accounting_role"]).startswith("excluded"):
                continue
        elif role == "pending":
            if not tx["is_pending_review"]:
                continue
        elif role == "active_expense":
            if tx["direction"] != "expense":
                continue
            if tx["accounting_role"] not in ("net_expense", "prepaid_transit", "fixed_large"):
                continue
            if int(tx["effective_cny_cents"] or 0) <= 0 and tx.get("user_flag") != "fixed_large":
                continue
        elif role != "all" and tx["accounting_role"] != role:
            continue

        if category != "all" and tx["category"] != category:
            continue
        if target_merchant and tx["norm_merchant"] != target_merchant:
            continue
        if min_cents > 0 and int(tx["effective_cny_base_cents"] or 0) < min_cents:
            continue
        if needle:
            hay = " ".join(
                [
                    tx["raw_merchant"],
                    tx["norm_merchant"],
                    tx["tx_type"],
                    tx["raw_remark"],
                    str(tx["raw_payload"].get("product", "")),
                ]
            ).lower()
            if needle not in hay:
                continue
        tx["links"] = links_by_tx.get(tx["id"], [])
        disp = extract_display_info(
            str(tx["raw_merchant"]),
            str(tx["norm_merchant"]),
            str(tx["raw_payload"].get("product", "")),
        )
        tx.update(disp)
        matched_rule_id: int | None = None
        if tx.get("category_source") == "merchant_rule":
            sub_k = str(disp.get("sub_merchant_key") or "")
            if sub_k and sub_k in merchant_rule_id_by_key:
                matched_rule_id = merchant_rule_id_by_key[sub_k]
            else:
                matched_rule_id = merchant_rule_id_by_key.get(str(tx["norm_merchant"]))
        tx["matched_merchant_rule_id"] = matched_rule_id
        filtered.append(tx)

    if sort == "amount_desc":
        filtered.sort(
            key=lambda t: (
                int(t["effective_cny_cents"] or 0)
                if int(t["effective_cny_cents"] or 0) > 0
                else int(t["effective_cny_base_cents"] or 0),
                t["tx_time"],
            ),
            reverse=True,
        )

    return filtered


@router.get("/export/markdown")
def download_markdown_report(request: Request, month: str = "all") -> Response:
    md = export_markdown_report(_get_repo(request), month=month)
    fname = f"bill_radar_report_{month}.md"
    return Response(
        content=md.encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/export/csv")
def download_csv_report(request: Request, month: str = "all") -> Response:
    csv_bytes = export_cleaned_csv(_get_repo(request), month=month)
    fname = f"bill_radar_cleaned_{month}.csv"
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


# --- Local model (Ollama) category suggestions: only on explicit user request ---


class AiGenerateRequest(BaseModel):
    month: str = "all"
    limit: int = Field(default=30, ge=1, le=100)


class AiAcceptRequest(BaseModel):
    category: str | None = None


@router.get("/ai/status")
def ai_status() -> dict[str, Any]:
    return local_llm.status()


@router.post("/ai/suggestions/generate")
def ai_generate_suggestions(request: Request, body: AiGenerateRequest) -> dict[str, Any]:
    repo = _get_repo(request)
    categories, _, _ = _get_all_categories(repo)
    session_factory = getattr(request.app.state, "ai_session_factory", local_llm.ollama_session)
    try:
        with session_factory() as (suggester, started_by_us):
            result = generate_suggestions(repo, suggester, categories, month=body.month, limit=body.limit)
    except local_llm.LocalLLMUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=503, detail=f"连接本机 Ollama 失败：{exc}") from exc
    return {**result, "started_ollama": started_by_us, "pending": pending_with_stats(repo)}


@router.get("/ai/suggestions")
def ai_list_suggestions(request: Request) -> list[dict[str, Any]]:
    return pending_with_stats(_get_repo(request))


@router.post("/ai/suggestions/{suggestion_id}/accept")
def ai_accept_suggestion(request: Request, suggestion_id: int, body: AiAcceptRequest) -> dict[str, Any]:
    repo = _get_repo(request)
    sug = repo.get_ai_suggestion(suggestion_id)
    if sug is None:
        raise HTTPException(status_code=404, detail="建议不存在")
    category = _validate_category_or_400(repo, body.category or sug["suggested_category"])
    rule_id = repo.upsert_merchant_category_rule(sug["merchant_key"], category)
    repo.set_ai_suggestion_status(suggestion_id, "accepted")
    summary = recompute_ledger(repo)
    return {"status": "ok", "rule_id": rule_id, "category": category, "recompute": summary}


@router.post("/ai/suggestions/{suggestion_id}/reject")
def ai_reject_suggestion(request: Request, suggestion_id: int) -> dict[str, Any]:
    repo = _get_repo(request)
    if not repo.set_ai_suggestion_status(suggestion_id, "rejected"):
        raise HTTPException(status_code=404, detail="建议不存在")
    return {"status": "ok"}
