"""Stable element-library duplicate key shared by manual and imported writes."""

from __future__ import annotations

import hashlib
import json


def locator_key(scope: str, locator_type: str, locator_value: str) -> str:
    return hashlib.sha256(
        json.dumps([scope, locator_type, locator_value], ensure_ascii=False).encode()
    ).hexdigest()
