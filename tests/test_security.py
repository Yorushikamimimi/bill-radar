"""Local-server hardening: static path traversal, cross-site writes, DNS rebinding."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from bill_radar.main import create_app

LOCAL = "http://127.0.0.1"


def _make_app(tmp_path: Path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>index</html>", encoding="utf-8")
    (dist / "logo.svg").write_text("<svg/>", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("TOP-SECRET", encoding="utf-8")
    return create_app(db_path=tmp_path / "sec.db", frontend_dist_dir=dist, downloads_dir=tmp_path)


def test_static_fallback_blocks_path_traversal(tmp_path: Path) -> None:
    with TestClient(_make_app(tmp_path), base_url=LOCAL) as client:
        for path in ("/..%2fsecret.txt", "/%2e%2e/secret.txt", "/..%2F..%2F" + tmp_path.name + "%2Fsecret.txt"):
            res = client.get(path)
            assert "TOP-SECRET" not in res.text
        assert client.get("/logo.svg").text == "<svg/>"
        assert "index" in client.get("/some/spa/route").text


def test_rejects_non_loopback_host(tmp_path: Path) -> None:
    with TestClient(_make_app(tmp_path), base_url=LOCAL) as client:
        assert client.get("/api/months", headers={"Host": "evil.example:18765"}).status_code == 400
        assert client.get("/", headers={"Host": "evil.example"}).status_code == 400
        assert client.get("/api/months", headers={"Host": "localhost:18765"}).status_code == 200
        assert client.get("/api/months").status_code == 200


def test_rejects_cross_site_writes(tmp_path: Path) -> None:
    with TestClient(_make_app(tmp_path), base_url=LOCAL) as client:
        evil = {"Origin": "https://evil.example", "Content-Type": "text/plain"}
        assert client.post("/api/ledger/reset", headers=evil).status_code == 403
        assert client.post("/api/ledger/reset", headers={"Origin": "null"}).status_code == 403
        assert client.post("/api/ledger/reset", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
        # Reads stay allowed; the browser's same-origin policy keeps responses private.
        assert client.get("/api/months", headers={"Origin": "https://evil.example"}).status_code == 200
        # The bundled UI (same origin) and the Vite dev proxy (localhost:5173) still work.
        assert client.post("/api/ledger/reset", headers={"Origin": "http://127.0.0.1:18765"}).status_code == 200
        assert client.post("/api/ledger/reset", headers={"Origin": "http://localhost:5173"}).status_code == 200
        assert client.post("/api/ledger/reset").status_code == 200
