"""Multipart/form-data encoding for API case requests."""

from __future__ import annotations

import secrets
from typing import Any


def _quoted(value: str) -> str:
    if "\r" in value or "\n" in value:
        raise ValueError("multipart 字段名或文件名不能包含换行")
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _content_type(value: str) -> str:
    if "\r" in value or "\n" in value:
        raise ValueError("multipart 部件类型不能包含换行")
    return value


def encode_multipart(
    data: dict[str, Any] | None,
    files: list[tuple[str, str, str, bytes]],
) -> tuple[bytes, str]:
    """Encode text parts and file parts; a zero-file body stays multipart."""

    boundary = f"----mtx{secrets.token_hex(16)}"
    chunks: list[bytes] = []
    for name, value in (data or {}).items():
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{_quoted(str(name))}"'
            f"\r\n\r\n{value}\r\n".encode()
        )
    for field, filename, content_type, content in files:
        chunks.append(
            (
                f"--{boundary}\r\nContent-Disposition: form-data; "
                f'name="{_quoted(field)}"; filename="{_quoted(filename)}"\r\n'
                f"Content-Type: {_content_type(content_type or 'application/octet-stream')}\r\n\r\n"
            ).encode()
        )
        chunks.append(content)
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"
