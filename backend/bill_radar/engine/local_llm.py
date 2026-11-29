"""On-demand local Ollama client used only for category *suggestions*.

Hard boundaries:
- Talks to 127.0.0.1 only (host is fixed; only the port can be overridden).
- Never runs inside ``recompute_ledger``; suggestions become rules only after
  the user accepts them, so the ledger stays deterministic and offline.
- If Ollama is not already running, the session starts ``ollama serve`` itself
  and stops it again afterwards; the model is always unloaded when done, so
  nothing keeps occupying memory once the batch finishes.
"""

from __future__ import annotations

import http.client
import json
import os
import shutil
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Protocol

OLLAMA_HOST = "127.0.0.1"
OLLAMA_PORT = int(os.environ.get("BILL_RADAR_OLLAMA_PORT", "11434"))
MODEL_ENV = "BILL_RADAR_OLLAMA_MODEL"
_MAC_APP_BINARY = Path("/Applications/Ollama.app/Contents/Resources/ollama")
_NON_CHAT_HINTS = ("embed", "bge", "minilm", "rerank")
UNSURE = "其他消费"


class LocalLLMUnavailable(RuntimeError):
    """Raised with a user-facing Chinese message when Ollama cannot be used."""


class CategorySuggester(Protocol):
    model: str

    def suggest(self, merchant: str, product: str, categories: list[str]) -> str: ...


def _request(method: str, path: str, body: dict[str, Any] | None = None, timeout: float = 120.0) -> Any:
    conn = http.client.HTTPConnection(OLLAMA_HOST, OLLAMA_PORT, timeout=timeout)
    try:
        payload = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if payload is not None else {}
        conn.request(method, path, body=payload, headers=headers)
        resp = conn.getresponse()
        data = resp.read()
        if resp.status >= 400:
            raise LocalLLMUnavailable(f"Ollama 返回错误 {resp.status}：{data[:200].decode('utf-8', 'replace')}")
        return json.loads(data) if data else {}
    finally:
        conn.close()


def is_running() -> bool:
    try:
        _request("GET", "/api/tags", timeout=2.0)
        return True
    except (OSError, LocalLLMUnavailable, ValueError):
        return False


def find_binary() -> str | None:
    found = shutil.which("ollama")
    if found:
        return found
    return str(_MAC_APP_BINARY) if _MAC_APP_BINARY.exists() else None


def list_models() -> list[str]:
    return [str(m.get("name", "")) for m in _request("GET", "/api/tags", timeout=5.0).get("models", [])]


def pick_model(names: list[str]) -> str:
    """Use the configured model, else prefer a Qwen3.5 9B chat model, else any chat model."""
    configured = os.environ.get(MODEL_ENV, "").strip()
    if configured:
        if configured not in names:
            raise LocalLLMUnavailable(f"本机 Ollama 里没有 {MODEL_ENV} 指定的模型：{configured}")
        return configured
    chat = [n for n in names if not any(h in n.lower() for h in _NON_CHAT_HINTS)]
    for n in chat:
        low = n.lower()
        if "qwen3.5" in low and "9b" in low:
            return n
    if chat:
        return chat[0]
    raise LocalLLMUnavailable("本机 Ollama 里没有可用的对话模型，请先下载一个（推荐 Qwen3.5-9B）")


def _prompt(merchant: str, product: str, categories: list[str]) -> str:
    return (
        "你是个人记账分类助手。根据账单里的商户名和商品描述，从下列分类中选一个最合适的。"
        f"如果仅凭名字无法判断这是什么消费（例如只有公司名、个人名或通用付款字样），必须选「{UNSURE}」，不要猜。\n"
        f"分类：{'、'.join(categories)}\n商户：{merchant}\n商品：{product or '（无）'}\n"
        '只输出 JSON：{"category": "分类名"}'
    )


def normalize_answer(raw: str, categories: list[str]) -> str:
    """Map the model's JSON answer onto a known category; anything else counts as unsure."""
    try:
        value = str(json.loads(raw).get("category", ""))
    except (ValueError, AttributeError):
        return UNSURE
    value = "".join(value.split())
    by_compact = {"".join(c.split()): c for c in categories}
    return by_compact.get(value, UNSURE)


class OllamaSuggester:
    def __init__(self, model: str) -> None:
        self.model = model

    def suggest(self, merchant: str, product: str, categories: list[str]) -> str:
        body = {
            "model": self.model,
            "stream": False,
            "think": False,
            "format": "json",
            "options": {"temperature": 0, "num_ctx": 2048},
            "messages": [{"role": "user", "content": _prompt(merchant, product, categories)}],
        }
        answer = _request("POST", "/api/chat", body, timeout=300.0)
        return normalize_answer(str(answer.get("message", {}).get("content", "")), categories)

    def unload(self) -> None:
        try:
            _request("POST", "/api/generate", {"model": self.model, "keep_alive": 0}, timeout=30.0)
        except (OSError, LocalLLMUnavailable, ValueError):
            pass


def _start_server(binary: str, wait_seconds: float = 20.0) -> subprocess.Popen[bytes]:
    env = dict(os.environ, OLLAMA_HOST=f"{OLLAMA_HOST}:{OLLAMA_PORT}")
    proc = subprocess.Popen(
        [binary, "serve"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise LocalLLMUnavailable("Ollama 启动失败，请手动打开 Ollama 后重试")
        if is_running():
            return proc
        time.sleep(0.3)
    proc.terminate()
    raise LocalLLMUnavailable("Ollama 启动超时，请手动打开 Ollama 后重试")


@contextmanager
def ollama_session() -> Iterator[tuple[OllamaSuggester, bool]]:
    """Yield (suggester, started_by_us); unload the model and stop a server we started."""
    proc: subprocess.Popen[bytes] | None = None
    if not is_running():
        binary = find_binary()
        if binary is None:
            raise LocalLLMUnavailable("没找到 Ollama，请先安装 Ollama 并下载对话模型")
        proc = _start_server(binary)
    suggester: OllamaSuggester | None = None
    try:
        suggester = OllamaSuggester(pick_model(list_models()))
        yield suggester, proc is not None
    finally:
        if suggester is not None:
            suggester.unload()
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


def status() -> dict[str, Any]:
    """Cheap check for the UI; never starts anything."""
    running = is_running()
    model = ""
    if running:
        try:
            model = pick_model(list_models())
        except (OSError, LocalLLMUnavailable, ValueError):
            model = ""
    return {"running": running, "installed": find_binary() is not None, "model": model}
