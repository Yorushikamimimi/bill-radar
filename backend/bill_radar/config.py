"""Application configuration with hard-coded local-only bindings."""

from __future__ import annotations

from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
BACKEND_DIR = PACKAGE_DIR.parent
ROOT_DIR = BACKEND_DIR.parent

DATA_DIR = ROOT_DIR / "data"
DEFAULT_DB_PATH = DATA_DIR / "bill_radar.db"
FRONTEND_DIST_DIR = ROOT_DIR / "frontend" / "dist"
FIXTURES_DIR = ROOT_DIR / "tests" / "fixtures"
RULES_DIR = PACKAGE_DIR / "rules"

# Hard-coded localhost binding to prevent any LAN/external exposure.
BIND_HOST = "127.0.0.1"
BIND_PORT = 18765
