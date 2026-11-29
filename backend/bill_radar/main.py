"""FastAPI application factory, local static UI hosting, and 127.0.0.1 CLI entrypoint."""

from __future__ import annotations

import argparse
import asyncio
import os
import socket
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from bill_radar.api.routes import router
from bill_radar.config import BIND_HOST, BIND_PORT, DEFAULT_DB_PATH, FRONTEND_DIST_DIR
from bill_radar.db.repository import LedgerRepository
from bill_radar.engine.pipeline import recompute_ledger

_STRICT_CSP = (
    "default-src 'self'; connect-src 'self'; img-src 'self' data:; "
    "style-src 'self' 'unsafe-inline'; script-src 'self'; "
    # 只允许夜灯控制台（本机 61702）把账本嵌进侧栏页，别的网站不能套框
    "frame-ancestors 'self' http://127.0.0.1:61702 http://localhost:61702"
)

# Only loopback host names are accepted, which blocks DNS-rebinding attacks
# where a malicious site re-points its own domain at 127.0.0.1.
_ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})
_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _strip_port(host: str) -> str:
    host = host.strip().lower()
    if host.startswith("["):
        end = host.find("]")
        return host[: end + 1] if end != -1 else host
    return host.rsplit(":", 1)[0] if ":" in host else host


def _is_loopback_origin(origin: str) -> bool:
    origin = origin.strip().lower()
    for scheme in ("http://", "https://"):
        if origin.startswith(scheme):
            return _strip_port(origin[len(scheme):].split("/", 1)[0]) in _ALLOWED_HOSTS
    return False


def _resolve_static_file(dist_dir: Path, full_path: str) -> Path | None:
    """Return a file inside dist_dir for full_path, or None if it escapes dist_dir."""
    if not full_path:
        return None
    root = dist_dir.resolve()
    candidate = (root / full_path).resolve()
    if not candidate.is_relative_to(root) or not candidate.is_file():
        return None
    return candidate


def create_app(
    *,
    db_path: Path | None = None,
    frontend_dist_dir: Path | None = None,
    downloads_dir: Path | None = None,
) -> FastAPI:
    target_db = db_path or DEFAULT_DB_PATH
    dist_dir = frontend_dist_dir or FRONTEND_DIST_DIR
    dl_dir = downloads_dir or (Path.home() / "Downloads")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        repo = LedgerRepository(target_db)
        if repo.count_raw_transactions() > 0:
            recompute_ledger(repo)
        app.state.repo = repo
        app.state.downloads_dir = dl_dir
        try:
            yield
        finally:
            repo.close()

    app = FastAPI(
        title="bill-radar",
        description="100% offline local personal bill reconciliation & subscription radar",
        version="0.1.0",
        lifespan=lifespan,
    )

    # One shared SQLite connection serves every request, so API calls are
    # serialized to keep a recompute from interleaving with reads or writes.
    api_lock = asyncio.Lock()

    @app.middleware("http")
    async def offline_csp_middleware(request: Request, call_next):
        if _strip_port(request.headers.get("host", "")) not in _ALLOWED_HOSTS:
            return JSONResponse({"detail": "仅允许通过 127.0.0.1 或 localhost 访问"}, status_code=400)
        is_api = request.url.path.startswith("/api/")
        if is_api and request.method in _UNSAFE_METHODS:
            origin = request.headers.get("origin")
            fetch_site = request.headers.get("sec-fetch-site", "").lower()
            if (origin is not None and not _is_loopback_origin(origin)) or fetch_site == "cross-site":
                return JSONResponse({"detail": "已拒绝来自其他网站的修改请求"}, status_code=403)
        if is_api:
            async with api_lock:
                response = await call_next(request)
        else:
            response = await call_next(request)
        if "text/html" in response.headers.get("content-type", ""):
            response.headers["Content-Security-Policy"] = _STRICT_CSP
            response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    app.include_router(router)

    if dist_dir.exists() and (dist_dir / "index.html").exists():
        assets_dir = dist_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/", include_in_schema=False)
        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa_fallback(full_path: str = ""):
            if full_path.startswith("api/"):
                return {"detail": "Not Found"}
            candidate = _resolve_static_file(dist_dir, full_path)
            if candidate is not None:
                return FileResponse(candidate)
            return FileResponse(dist_dir / "index.html")

    return app


app = create_app()


def _find_available_port(preferred_port: int, max_tries: int = 20) -> int:
    """Return preferred_port if free on 127.0.0.1, otherwise scan upward for a free port."""
    for offset in range(max_tries):
        candidate = preferred_port + offset
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind((BIND_HOST, candidate))
            return candidate
        except OSError:
            continue
        finally:
            sock.close()
    raise RuntimeError(
        f"无法在 127.0.0.1 找到可用端口（已检查 {preferred_port}..{preferred_port + max_tries - 1}）"
    )


def run_cli(argv: list[str] | None = None) -> None:
    """Launch bill-radar strictly bound to 127.0.0.1."""
    parser = argparse.ArgumentParser(description="bill-radar 本地离线账单雷达")
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help=f"指定本机监听端口（默认 {BIND_PORT}，被占用时自动顺延）",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="指定 SQLite 账本文件（默认 data/bill_radar.db；演示或测试时指向别的文件，不碰真实账本）",
    )
    args = parser.parse_args(argv)

    if args.port is not None:
        chosen_port = args.port
    else:
        preferred = int(os.environ.get("BILL_RADAR_PORT", str(BIND_PORT)))
        chosen_port = _find_available_port(preferred)
        if chosen_port != preferred:
            print(f"提示：端口 {preferred} 已被其他本地服务占用，已自动切换至空闲端口 {chosen_port}")

    print(f"Starting bill-radar (100% offline local mode) at http://127.0.0.1:{chosen_port}")
    if args.db:
        print(f"使用账本文件：{Path(args.db).expanduser().resolve()}")
    uvicorn.run(
        create_app(db_path=Path(args.db).expanduser().resolve()) if args.db else "bill_radar.main:app",
        host=BIND_HOST,
        port=chosen_port,
        reload=False,
    )


if __name__ == "__main__":
    run_cli()
