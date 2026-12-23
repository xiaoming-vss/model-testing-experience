"""正式功能用例的同步基线只包含可影响覆盖结论的内容。"""

import hashlib
import json
from datetime import datetime
from typing import Any, Protocol


class FunctionContent(Protocol):
    title: str
    content_json: dict[str, Any]
    invalidated_at: datetime | None


def function_case_sync_hash(case: FunctionContent) -> str:
    payload = {
        "title": case.title,
        "content": case.content_json,
        "invalidated": case.invalidated_at is not None,
    }
    return hashlib.sha256(
        json.dumps(
            payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def review_reason(case: FunctionContent, synced_hash: str) -> str:
    if case.invalidated_at is not None:
        return "上游功能用例已失效，请确认解绑或同步失效 UI 用例"
    if function_case_sync_hash(case) != synced_hash:
        return "上游功能用例内容已变更，请核对 UI 步骤与断言"
    return ""
