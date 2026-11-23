"""Local offline ~/Downloads bill file scanner with strict path-traversal guards."""

from __future__ import annotations

import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

_ALLOWED_EXTENSIONS = {".zip", ".xlsx", ".csv"}
_BILL_KEYWORDS = (
    "微信",
    "支付宝",
    "wechat",
    "alipay",
    "账单",
    "交易明细",
    "流水",
    "credit",
    "card",
    "statement",
    "cmb",
    "招行",
    "银行",
)


def _detect_likely_channel(file_name: str) -> str:
    lowered = file_name.lower()
    if "微信" in file_name or "wechat" in lowered:
        return "wechat"
    if "支付宝" in file_name or "alipay" in lowered:
        return "alipay"
    if any(k in lowered or k in file_name for k in ("cmb", "招行", "银行", "credit", "card", "statement")):
        return "bank_csv"
    return "unknown"


def _is_encrypted_zip(path: Path) -> bool:
    if path.suffix.lower() != ".zip":
        return False
    try:
        with zipfile.ZipFile(path, "r") as zf:
            return any((info.flag_bits & 0x1) != 0 for info in zf.infolist())
    except (zipfile.BadZipFile, OSError):
        return False


def scan_downloads_dir(
    downloads_dir: Path,
    *,
    show_all: bool = False,
    limit: int = 30,
) -> list[dict[str, Any]]:
    """Scan direct children of downloads_dir for candidate bill exports without extracting them."""
    if not downloads_dir.exists() or not downloads_dir.is_dir():
        return []

    resolved_root = downloads_dir.resolve()
    candidates: list[dict[str, Any]] = []

    for entry in downloads_dir.iterdir():
        try:
            if entry.is_dir():
                continue
            resolved = entry.resolve()
            if resolved.parent != resolved_root or not resolved.is_file():
                continue
        except OSError:
            continue

        ext = entry.suffix.lower()
        if ext not in _ALLOWED_EXTENSIONS:
            continue

        name = entry.name
        if name.startswith("~$") or name.startswith("."):
            continue

        lowered = name.lower()
        if not show_all and not any(kw in name or kw in lowered for kw in _BILL_KEYWORDS):
            continue

        try:
            stat = resolved.stat()
        except OSError:
            continue

        candidates.append(
            {
                "file_name": name,
                "size_bytes": int(stat.st_size),
                "modified_at": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                "ext": ext,
                "is_encrypted_zip": _is_encrypted_zip(resolved),
                "likely_channel": _detect_likely_channel(name),
                "_mtime": stat.st_mtime,
            }
        )

    candidates.sort(key=lambda item: item["_mtime"], reverse=True)
    result: list[dict[str, Any]] = []
    for item in candidates[:limit]:
        item.pop("_mtime", None)
        result.append(item)
    return result


def read_safe_download_file(downloads_dir: Path, file_name: str) -> bytes:
    """Safely read a single direct-child bill file from downloads_dir; reject traversal."""
    cleaned = (file_name or "").strip()
    if (
        not cleaned
        or "/" in cleaned
        or "\\" in cleaned
        or ".." in cleaned
        or cleaned != Path(cleaned).name
    ):
        raise ValueError(f"非法文件名：{file_name}")

    if not downloads_dir.exists() or not downloads_dir.is_dir():
        raise ValueError("本地下载目录不存在")

    resolved_root = downloads_dir.resolve()
    candidate = downloads_dir / cleaned
    try:
        resolved = candidate.resolve()
    except OSError as exc:
        raise ValueError(f"无法访问文件：{cleaned}") from exc

    if resolved.parent != resolved_root or not resolved.is_file():
        raise ValueError(f"仅允许读取下载目录内的一级有效文件：{cleaned}")

    if resolved.suffix.lower() not in _ALLOWED_EXTENSIONS:
        raise ValueError(f"不支持的文件类型：{resolved.suffix}")

    return resolved.read_bytes()
