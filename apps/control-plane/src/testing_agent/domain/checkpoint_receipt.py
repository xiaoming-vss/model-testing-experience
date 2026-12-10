"""Canonical AI checkpoint payload digest and private output-context field."""

import hashlib
import hmac
import json
import re
from typing import Any

CHECKPOINT_RECEIPT_KEY = "_checkpointReceiptV1"


def checkpoint_digest(config: dict[str, Any], summary: dict[str, Any] | None) -> str:
    canonical = json.dumps(
        {"configJson": config, "resultSummaryJson": summary},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class CheckpointReceiptSigner:
    """Authenticate persisted receipts with a purpose-specific server key."""

    def __init__(self, signing_kid: str, verification_keys: dict[str, str]) -> None:
        self._signing_kid = signing_kid
        self._verification_keys = verification_keys

    def _signature(self, kid: str, identity: tuple[str, str, str, str], digest: str) -> str:
        key = hmac.digest(
            bytes.fromhex(self._verification_keys[kid]), b"mtx/ai-checkpoint-receipt/v1", "sha256"
        )
        content = json.dumps((kid, *identity, digest), separators=(",", ":"), ensure_ascii=True)
        return hmac.new(key, content.encode("ascii"), hashlib.sha256).hexdigest()

    def seal(self, identity: tuple[str, str, str, str], digest: str) -> dict[str, str] | None:
        kid = self._signing_kid
        if not kid:
            return None
        return {"kid": kid, "digest": digest, "signature": self._signature(kid, identity, digest)}

    def verified_digest(self, identity: tuple[str, str, str, str], stored: Any) -> str | None:
        if not isinstance(stored, dict) or stored.keys() != {"kid", "digest", "signature"}:
            return None
        kid, digest, signature = stored["kid"], stored["digest"], stored["signature"]
        if (
            not isinstance(kid, str)
            or kid not in self._verification_keys
            or not isinstance(digest, str)
            or re.fullmatch(r"[0-9a-f]{64}", digest) is None
            or not isinstance(signature, str)
            or re.fullmatch(r"[0-9a-f]{64}", signature) is None
        ):
            return None
        return (
            digest
            if hmac.compare_digest(signature, self._signature(kid, identity, digest))
            else None
        )
