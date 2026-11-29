"""Automated privacy and offline hard-line guard tests."""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend" / "bill_radar"
FRONTEND_DIR = ROOT_DIR / "frontend"

FORBIDDEN_IMPORTS = {"requests", "aiohttp", "httpx", "urllib3", "urllib.request"}
# The only module allowed to open HTTP connections: the on-demand local Ollama client.
LOCAL_LLM_FILE = BACKEND_DIR / "engine" / "local_llm.py"
LOCAL_ONLY_HTTP_IMPORTS = {"http.client", "http"}
URL_PATTERN = re.compile(r"https?://[^\s'\"`<>)]+", re.IGNORECASE)
ALLOWED_LOCAL_PREFIXES = ("http://127.0.0.1", "http://localhost")
SENSITIVE_EXTENSIONS = {".csv", ".xlsx", ".xls", ".zip", ".pdf", ".db", ".sqlite", ".sqlite3"}


def _is_allowed_local_url(url: str) -> bool:
    lowered = url.lower()
    return any(lowered.startswith(prefix) for prefix in ALLOWED_LOCAL_PREFIXES)


def test_gitignore_protects_real_bills_and_dbs() -> None:
    gitignore = (ROOT_DIR / ".gitignore").read_text(encoding="utf-8")
    for pattern in ("data/", "*.db", "*.csv", "*.xlsx", "*.zip", "*.pdf", "!tests/fixtures/**"):
        assert pattern in gitignore, f".gitignore missing required rule: {pattern}"


def test_backend_no_network_imports_or_external_urls() -> None:
    py_files = sorted(BACKEND_DIR.rglob("*.py"))
    assert py_files, "Expected Python source files in backend/bill_radar"

    for py_file in py_files:
        text = py_file.read_text(encoding="utf-8")
        assert "0.0.0.0" not in text, f"Forbidden wildcard bind 0.0.0.0 found in {py_file}"

        tree = ast.parse(text, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name not in FORBIDDEN_IMPORTS, (
                        f"Forbidden network import {alias.name} in {py_file}"
                    )
                    if py_file != LOCAL_LLM_FILE:
                        assert alias.name not in LOCAL_ONLY_HTTP_IMPORTS, (
                            f"HTTP client import {alias.name} only allowed in local_llm.py, found in {py_file}"
                        )
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                top = mod.split(".")[0]
                assert mod not in FORBIDDEN_IMPORTS and top not in FORBIDDEN_IMPORTS - {"urllib.request"}, (
                    f"Forbidden network import from {mod} in {py_file}"
                )
                if py_file != LOCAL_LLM_FILE:
                    assert mod not in LOCAL_ONLY_HTTP_IMPORTS, (
                        f"HTTP client import from {mod} only allowed in local_llm.py, found in {py_file}"
                    )

        for match in URL_PATTERN.findall(text):
            assert _is_allowed_local_url(match), f"External URL found in backend {py_file}: {match}"


def test_local_llm_client_is_pinned_to_loopback() -> None:
    from bill_radar.engine import local_llm

    assert local_llm.OLLAMA_HOST == "127.0.0.1"
    text = LOCAL_LLM_FILE.read_text(encoding="utf-8")
    assert text.count("HTTPConnection(") == 1 and "HTTPConnection(OLLAMA_HOST," in text
    assert "HTTPSConnection" not in text


def test_frontend_offline_csp_and_no_external_urls() -> None:
    if not FRONTEND_DIR.exists():
        return

    index_html = FRONTEND_DIR / "index.html"
    if index_html.exists():
        html = index_html.read_text(encoding="utf-8")
        assert "Content-Security-Policy" in html, "frontend/index.html missing strict CSP meta tag"
        assert "default-src 'self'" in html, "CSP must enforce default-src 'self'"
        assert "connect-src 'self'" in html, "CSP must enforce connect-src 'self'"
        for match in URL_PATTERN.findall(html):
            assert _is_allowed_local_url(match), f"External URL in frontend/index.html: {match}"

    src_dir = FRONTEND_DIR / "src"
    if src_dir.exists():
        for src_file in sorted(src_dir.rglob("*")):
            if src_file.is_file() and src_file.suffix in {".ts", ".tsx", ".js", ".jsx", ".css"}:
                content = src_file.read_text(encoding="utf-8")
                for match in URL_PATTERN.findall(content):
                    assert _is_allowed_local_url(match), f"External URL in {src_file}: {match}"


def test_no_stray_real_bill_files_in_repo() -> None:
    ignored_roots = {".venv", "node_modules", "dist", "data", ".git", "__pycache__", ".pytest_cache"}
    fixtures_root = ROOT_DIR / "tests" / "fixtures"

    for path in ROOT_DIR.rglob("*"):
        if not path.is_file():
            continue
        if any(part in ignored_roots for part in path.parts):
            continue
        if fixtures_root in path.parents:
            continue
        assert path.suffix.lower() not in SENSITIVE_EXTENSIONS, (
            f"Unexpected bill/database file outside tests/fixtures or data/: {path}"
        )
