"""Tests for read-only repository mode, bill Q&A CLI, and prompt/skill artifacts."""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

import pytest
import yaml

from bill_radar.db.repository import LedgerRepository
from bill_radar.engine.pipeline import recompute_ledger
from bill_radar.parsers.base import parse_file_bytes
from bill_radar.qa_query import main as qa_main

ROOT_DIR = Path(__file__).resolve().parent.parent
FIXTURES = ROOT_DIR / "tests" / "fixtures"
ALLOWED_LOCAL_PREFIXES = ("http://127.0.0.1", "http://localhost")
URL_PATTERN = re.compile(r"https?://[^\s'\"`<>)]+", re.IGNORECASE)


@pytest.fixture()
def synthetic_db(tmp_path: Path) -> tuple[Path, dict]:
    """Create a temporary SQLite ledger seeded purely from synthetic test fixtures."""
    golden = json.loads((FIXTURES / "golden_truth.json").read_text(encoding="utf-8"))
    db_path = tmp_path / "synthetic_qa.db"
    repo = LedgerRepository(db_path)
    try:
        for fname in golden["files"]:
            content = (FIXTURES / fname).read_bytes()
            for res in parse_file_bytes(
                file_name=fname,
                content=content,
                zip_passwords={fname: golden["zip_password"]},
            ):
                repo.insert_batch_and_transactions(
                    file_name=res.file_name,
                    file_sha256=res.file_sha256,
                    channel=res.channel,
                    transactions=res.transactions,
                )
        recompute_ledger(repo)
    finally:
        repo.close()
    return db_path, golden


def test_repository_readonly_mode(synthetic_db: tuple[Path, dict], tmp_path: Path) -> None:
    missing_path = tmp_path / "does_not_exist.db"
    with pytest.raises(FileNotFoundError):
        LedgerRepository(missing_path, readonly=True)
    assert not missing_path.exists()

    db_path, golden = synthetic_db
    repo = LedgerRepository(db_path, readonly=True)
    try:
        assert repo.readonly is True
        assert repo.list_months() == ["2026-10", "2026-09", "2026-08"]
        joined = repo.list_joined_transactions()
        assert len(joined) == golden["counts"]["unique_raw_transactions"]

        with pytest.raises(sqlite3.OperationalError):
            repo.upsert_override(
                target_type="setting",
                target_key="exclude_prepaid_transit",
                decision="on",
            )
    finally:
        repo.close()


def test_qa_query_summary_json_and_markdown(
    synthetic_db: tuple[Path, dict], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db_path, golden = synthetic_db

    rc = qa_main(["--db", str(db_path), "summary", "--month", "all", "--format", "json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)

    assert payload["months"] == ["2026-10", "2026-09", "2026-08"]
    assert len(payload["batches"]) == len(golden["files"])
    assert payload["overview"]["net_expense_cents"] == golden["monthly_net_expense_cents"]["initial"]["total"]
    assert payload["overview"]["net_expense_yuan"] == f"{golden['monthly_net_expense_cents']['initial']['total'] / 100:.2f}"
    assert "unclassified_merchants" in payload["overview"]
    assert len(payload["subscriptions"]) == golden["expected_subscriptions"]["count"]
    assert len(payload["pending_reviews"]) == golden["counts"]["initial_pending_review_count"]
    assert set(payload["user_rules_summary"].keys()) >= {
        "custom_categories_count",
        "custom_categories",
        "merchant_rules_count",
        "merchant_rules",
        "keyword_rules_count",
        "keyword_rules",
    }

    rc_md = qa_main(["--db", str(db_path), "summary", "--month", "all", "--format", "markdown"])
    assert rc_md == 0
    md_out = capsys.readouterr().out
    assert "真实净花销拆解" in md_out
    assert "消费分类占比" in md_out
    assert "订阅防刺客雷达清单" in md_out
    assert "2026-10" in md_out and "2026-09" in md_out and "2026-08" in md_out

    rc_missing = qa_main(["--db", str(tmp_path / "missing.db"), "summary"])
    assert rc_missing == 2
    assert "不存在" in capsys.readouterr().err


def test_qa_query_transactions_filters_and_raw_fields(
    synthetic_db: tuple[Path, dict], capsys: pytest.CaptureFixture[str]
) -> None:
    db_path, golden = synthetic_db

    # 1) Full raw records via --role all --format json
    rc = qa_main(["--db", str(db_path), "transactions", "--role", "all", "--format", "json"])
    assert rc == 0
    all_res = json.loads(capsys.readouterr().out)
    txs = all_res["transactions"]
    assert all_res["summary"]["matched_count"] == golden["counts"]["unique_raw_transactions"]
    assert len(txs) == golden["counts"]["unique_raw_transactions"]

    roles_present = {t["accounting_role"] for t in txs}
    assert any(r.startswith("excluded") for r in roles_present)
    assert any(t["category"] == "其他消费" for t in txs)
    sample = txs[0]
    for field in (
        "raw_merchant",
        "product",
        "raw_remark",
        "tx_type",
        "payment_method",
        "accounting_role",
        "direction",
    ):
        assert field in sample

    # 2) TSV output formatting & # summary header
    rc_tsv = qa_main(["--db", str(db_path), "transactions", "--role", "active_expense", "--format", "tsv"])
    assert rc_tsv == 0
    tsv_lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert tsv_lines[0].startswith("# summary: ")
    tsv_summary = json.loads(tsv_lines[0][len("# summary: ") :])
    assert tsv_summary["sum_net_cny_cents"] == golden["monthly_net_expense_cents"]["initial"]["total"]

    headers = tsv_lines[1].split("\t")
    assert headers == [
        "id",
        "tx_time",
        "channel",
        "direction",
        "accounting_role",
        "net_cny",
        "base_cny",
        "orig_amt",
        "category",
        "category_source",
        "user_flag",
        "display_title",
        "platform_tag",
        "raw_merchant",
        "product",
        "raw_remark",
        "tx_type",
        "payment_method",
    ]
    assert len(tsv_lines) == 2 + tsv_summary["returned_count"]
    for row_line in tsv_lines[2:]:
        assert len(row_line.split("\t")) == len(headers)

    # 3) Month filter
    rc_month = qa_main(
        ["--db", str(db_path), "transactions", "--month", "2026-09", "--role", "active_expense", "--format", "json"]
    )
    assert rc_month == 0
    month_res = json.loads(capsys.readouterr().out)
    assert month_res["summary"]["sum_net_cny_cents"] == golden["monthly_net_expense_cents"]["initial"]["2026-09"]
    assert all(t["tx_time"].startswith("2026-09") for t in month_res["transactions"])

    # 4) Date range filter (--from / --to)
    rc_range = qa_main(
        [
            "--db",
            str(db_path),
            "transactions",
            "--from",
            "2026-10-01",
            "--to",
            "2026-10-10",
            "--role",
            "all",
            "--format",
            "json",
        ]
    )
    assert rc_range == 0
    range_res = json.loads(capsys.readouterr().out)
    assert range_res["summary"]["matched_count"] > 0
    assert all("2026-10-01" <= t["tx_time"][:10] <= "2026-10-10" for t in range_res["transactions"])

    # 5) Excluded role filter
    rc_exc = qa_main(["--db", str(db_path), "transactions", "--role", "excluded", "--format", "json"])
    assert rc_exc == 0
    exc_res = json.loads(capsys.readouterr().out)
    assert exc_res["summary"]["matched_count"] > 0
    assert all(t["accounting_role"].startswith("excluded") for t in exc_res["transactions"])

    # 6) Keyword search --q
    rc_q = qa_main(["--db", str(db_path), "transactions", "--q", "OPENAI", "--role", "all", "--format", "json"])
    assert rc_q == 0
    q_res = json.loads(capsys.readouterr().out)
    assert q_res["summary"]["matched_count"] == 3
    assert all("OPENAI" in t["raw_merchant"] for t in q_res["transactions"])

    # 7) --min-yuan, --sort amount_desc, --limit
    rc_lim = qa_main(
        [
            "--db",
            str(db_path),
            "transactions",
            "--role",
            "active_expense",
            "--min-yuan",
            "100",
            "--sort",
            "amount_desc",
            "--limit",
            "3",
            "--format",
            "json",
        ]
    )
    assert rc_lim == 0
    lim_res = json.loads(capsys.readouterr().out)
    assert lim_res["summary"]["matched_count"] >= 3
    assert lim_res["summary"]["returned_count"] == 3
    assert len(lim_res["transactions"]) == 3
    amounts = [t["effective_cny_cents"] for t in lim_res["transactions"]]
    assert all(a >= 10000 for a in amounts)
    assert amounts == sorted(amounts, reverse=True)


def test_qa_query_inspect_and_merchants(
    synthetic_db: tuple[Path, dict], capsys: pytest.CaptureFixture[str]
) -> None:
    db_path, golden = synthetic_db

    # Find an excluded_dup transaction to verify populated reconcile_links
    rc = qa_main(["--db", str(db_path), "transactions", "--role", "excluded", "--format", "json"])
    assert rc == 0
    dup_res = json.loads(capsys.readouterr().out)
    dup_txs = [t for t in dup_res["transactions"] if t["accounting_role"] == "excluded_dup"]
    assert dup_txs
    target_id = int(dup_txs[0]["id"])

    # Inspect valid + missing ID
    rc_ins = qa_main(["--db", str(db_path), "inspect", str(target_id), "999999"])
    assert rc_ins == 0
    ins_res = json.loads(capsys.readouterr().out)
    assert ins_res["missing_ids"] == [999999]
    assert len(ins_res["transactions"]) == 1
    item = ins_res["transactions"][0]
    assert item["id"] == target_id
    assert isinstance(item["raw_payload"], dict)
    assert len(item["rule_trace"]) >= 1
    assert "display_title" in item["display_info"]
    assert len(item["reconcile_links"]) >= 1
    assert item["reconcile_links"][0]["counterpart"] is not None

    # Merchants aggregation JSON matches active expense net total
    rc_mer = qa_main(
        ["--db", str(db_path), "merchants", "--role", "active_expense", "--limit", "0", "--format", "json"]
    )
    assert rc_mer == 0
    mer_res = json.loads(capsys.readouterr().out)
    assert mer_res["summary"]["sum_net_cny_cents"] == golden["monthly_net_expense_cents"]["initial"]["total"]
    assert sum(m["sum_net_cny_cents"] for m in mer_res["merchants"]) == mer_res["summary"]["sum_net_cny_cents"]
    net_list = [m["sum_net_cny_cents"] for m in mer_res["merchants"]]
    assert net_list == sorted(net_list, reverse=True)

    # Merchants TSV output
    rc_mer_tsv = qa_main(
        ["--db", str(db_path), "merchants", "--role", "active_expense", "--limit", "5", "--format", "tsv"]
    )
    assert rc_mer_tsv == 0
    mer_lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert mer_lines[0].startswith("# summary: ")
    assert mer_lines[1].startswith("merchant_key\tdisplay_title\t")
    assert len(mer_lines) == 2 + 5


def test_prompt_and_skill_files_integrity() -> None:
    prompt_file = ROOT_DIR / "prompts" / "bill_qa_agent.md"
    skill_file = ROOT_DIR / ".agents" / "skills" / "bill-qa" / "SKILL.md"

    assert prompt_file.is_file(), "prompts/bill_qa_agent.md must exist"
    assert skill_file.is_file(), ".agents/skills/bill-qa/SKILL.md must exist"

    prompt_text = prompt_file.read_text(encoding="utf-8")
    skill_text = skill_file.read_text(encoding="utf-8")

    # Validate YAML frontmatter of SKILL.md
    match = re.match(r"^---\n(.*?)\n---\n", skill_text, flags=re.DOTALL)
    assert match is not None, "SKILL.md missing YAML frontmatter"
    frontmatter = yaml.safe_load(match.group(1))
    assert frontmatter["name"] == "bill-qa"
    assert isinstance(frontmatter["description"], str) and len(frontmatter["description"].strip()) > 20

    assert "prompts/bill_qa_agent.md" in skill_text
    assert "bill_radar.qa_query" in skill_text
    assert "bill_radar.qa_query" in prompt_text

    for label, text in [("prompts/bill_qa_agent.md", prompt_text), (".agents/skills/bill-qa/SKILL.md", skill_text)]:
        for url in URL_PATTERN.findall(text):
            assert any(url.lower().startswith(prefix) for prefix in ALLOWED_LOCAL_PREFIXES), (
                f"Forbidden external URL in {label}: {url}"
            )
