"""In-memory ZIP archive extraction supporting ZipCrypto and AES-256 encrypted bills."""

from __future__ import annotations

import io
import zipfile
from pathlib import PurePosixPath

import pyzipper

from bill_radar.parsers.base import UnsupportedBillFormatError, ZipPasswordRequiredError

_SUPPORTED_INNER_EXTS = {".csv", ".xlsx"}


def _decode_zip_filename(info: zipfile.ZipInfo) -> str:
    raw_name = info.filename
    if info.flag_bits & 0x800:
        return raw_name
    try:
        return raw_name.encode("cp437").decode("gb18030")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return raw_name


def extract_zip_in_memory(
    *,
    file_name: str,
    content: bytes,
    password: str | None = None,
) -> list[tuple[str, bytes]]:
    """Extract supported bill files purely in memory without writing secrets or raw files to disk."""
    bio = io.BytesIO(content)
    extracted: list[tuple[str, bytes]] = []

    try:
        with pyzipper.AESZipFile(bio, "r") as zf:
            infos = zf.infolist()
            needs_pwd = any(bool(info.flag_bits & 0x1) for info in infos if not info.is_dir())
            if needs_pwd and not password:
                raise ZipPasswordRequiredError(file_name=file_name, reason="missing")
            if password:
                zf.setpassword(password.encode("utf-8"))

            for info in infos:
                if info.is_dir():
                    continue
                decoded_name = _decode_zip_filename(info)
                pure = PurePosixPath(decoded_name)
                if "__MACOSX" in pure.parts or pure.name.startswith("._"):
                    continue
                if pure.suffix.lower() not in _SUPPORTED_INNER_EXTS:
                    continue
                try:
                    data = zf.read(info.filename)
                except (RuntimeError, zipfile.BadZipFile) as exc:
                    raise ZipPasswordRequiredError(file_name=file_name, reason="invalid") from exc
                extracted.append((pure.name, data))
    except ZipPasswordRequiredError:
        raise
    except zipfile.BadZipFile as exc:
        raise UnsupportedBillFormatError(f"无法读取损坏的压缩包：{file_name}") from exc

    if not extracted:
        raise UnsupportedBillFormatError(f"压缩包 {file_name} 中未找到 .csv 或 .xlsx 账单文件")

    return extracted
