"""Local-model category suggestions, exercised with a fake model (no Ollama needed)."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

from fastapi.testclient import TestClient

from bill_radar.engine import local_llm
from bill_radar.engine.pipeline import recompute_ledger
from bill_radar.main import create_app


class FakeSuggester:
    model = "fake-model"

    def __init__(self) -> None:
        self.calls: list[str] = []

    def suggest(self, merchant: str, product: str, categories: list[str]) -> str:
        self.calls.append(merchant)
        return "餐饮与外卖" if len(self.calls) == 1 else local_llm.UNSURE


def _load_with_unknown_merchants(client: TestClient) -> None:
    """Demo fixtures are fully classified, so rename two expenses to merchants the rules cannot know."""
    client.post("/api/demo/load-fixtures")
    repo = client.app.state.repo
    rows = repo.conn.execute(
        "SELECT r.id FROM raw_transactions r JOIN tx_effective_state s ON s.tx_id = r.id "
        "WHERE r.direction = 'expense' AND s.accounting_role = 'net_expense' ORDER BY r.id LIMIT 3"
    ).fetchall()
    names = ["青禾小馆", "杭州某某企业管理有限公司", "杭州某某企业管理有限公司"]
    with repo.conn:
        for row, name in zip(rows, names):
            repo.conn.execute(
                "UPDATE raw_transactions SET raw_merchant = ?, norm_merchant = ?, raw_remark = '', "
                "tx_type = '商户消费', raw_payload_json = '{}' WHERE id = ?",
                (name, name, row["id"]),
            )
    recompute_ledger(repo)


def _client(tmp_path: Path, fake: FakeSuggester, *, unavailable: bool = False) -> TestClient:
    app = create_app(db_path=tmp_path / "ai.db")

    @contextmanager
    def session():
        if unavailable:
            raise local_llm.LocalLLMUnavailable("没找到 Ollama")
        yield fake, False

    app.state.ai_session_factory = session
    return TestClient(app, base_url="http://127.0.0.1")


def test_suggestions_are_asked_once_and_only_applied_after_accept(tmp_path: Path) -> None:
    fake = FakeSuggester()
    with _client(tmp_path, fake) as client:
        _load_with_unknown_merchants(client)
        before = {t["id"]: t["category"] for t in client.get("/api/transactions?month=all").json()}
        res = client.post("/api/ai/suggestions/generate", json={}).json()
        assert res == {**res, "asked": 2, "suggested": 1, "unsure": 1}
        # Suggestions alone must not change any category.
        after_gen = {t["id"]: t["category"] for t in client.get("/api/transactions?month=all").json()}
        assert after_gen == before

        pending = client.get("/api/ai/suggestions").json()
        assert len(pending) == 1 and pending[0]["suggested_category"] == "餐饮与外卖"
        # Second run asks nothing new: every merchant is remembered, even "unsure" ones.
        assert client.post("/api/ai/suggestions/generate", json={}).json()["asked"] == 0

        assert client.post(f"/api/ai/suggestions/{pending[0]['id']}/accept", json={}).status_code == 200
        rules = client.get("/api/merchant-rules").json()
        assert any(r["norm_merchant"] == pending[0]["merchant_key"] and r["category"] == "餐饮与外卖" for r in rules)
        assert client.get("/api/ai/suggestions").json() == []
        now = client_categories(client)
        changed = [i for i, c in now.items() if c != before[i]]
        assert len(changed) == pending[0]["tx_count"] and all(now[i] == "餐饮与外卖" for i in changed)


def client_categories(client: TestClient) -> dict[int, str]:
    return {t["id"]: t["category"] for t in client.get("/api/transactions?month=all").json()}


def test_reject_and_invalid_category(tmp_path: Path) -> None:
    fake = FakeSuggester()
    with _client(tmp_path, fake) as client:
        _load_with_unknown_merchants(client)
        client.post("/api/ai/suggestions/generate", json={})
        sid = client.get("/api/ai/suggestions").json()[0]["id"]
        assert client.post(f"/api/ai/suggestions/{sid}/accept", json={"category": "不存在的分类"}).status_code == 400
        assert client.post(f"/api/ai/suggestions/{sid}/reject").status_code == 200
        assert client.get("/api/ai/suggestions").json() == []


def test_unavailable_ollama_returns_clear_503(tmp_path: Path) -> None:
    with _client(tmp_path, FakeSuggester(), unavailable=True) as client:
        res = client.post("/api/ai/suggestions/generate", json={})
        assert res.status_code == 503 and "Ollama" in res.json()["detail"]


def test_normalize_answer_and_model_pick(monkeypatch) -> None:
    cats = ["餐饮与外卖", "AI与软件订阅", "其他消费"]
    assert local_llm.normalize_answer('{"category": "AI 与软件订阅"}', cats) == "AI与软件订阅"
    assert local_llm.normalize_answer('{"category": "瞎编的类"}', cats) == "其他消费"
    assert local_llm.normalize_answer("not json", cats) == "其他消费"
    monkeypatch.delenv(local_llm.MODEL_ENV, raising=False)
    names = ["bge-m3:latest", "qwen3-coder:30b", "x/Qwen3.5-9B-GGUF:Q4_K_M"]
    assert local_llm.pick_model(names) == "x/Qwen3.5-9B-GGUF:Q4_K_M"
    assert local_llm.pick_model(["bge-m3:latest", "llama3:8b"]) == "llama3:8b"
