"""Deployment settings and signing for versioned Worker lease proofs."""

import hashlib
import hmac
import json
import re
from dataclasses import dataclass, field
from typing import Any

WORKER_PROTOCOL_LOGGER = "testing_agent.worker_protocol"

LEASE_PROOF_CAPABILITY = "lease-proof-v1"
CHECKPOINT_CAPABILITY = "checkpoint-receipt-v1"
HEARTBEAT_ACK_CAPABILITY = "heartbeat-ack-v1"
WORKER_PROTOCOL_CAPABILITIES = {
    LEASE_PROOF_CAPABILITY,
    CHECKPOINT_CAPABILITY,
    HEARTBEAT_ACK_CAPABILITY,
}

WORKER_PROTOCOL_KID_PATTERN = r"[A-Za-z0-9_-]{1,32}"
_KID = re.compile(WORKER_PROTOCOL_KID_PATTERN)
_KEY = re.compile(r"[0-9a-fA-F]{64}")
_PROOF = re.compile(rf"v1\.({WORKER_PROTOCOL_KID_PATTERN})\.([0-9a-f]{{64}})")


@dataclass(frozen=True, slots=True)
class WorkerProtocolSettings:
    advertise_v1: bool = False
    strict_reads: bool = False
    strict_checkpoints: bool = False
    signing_kid: str = ""
    verification_keys: dict[str, str] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        if any(
            type(value) is not bool
            for value in (self.advertise_v1, self.strict_reads, self.strict_checkpoints)
        ):
            raise ValueError("worker_protocol switches must be booleans")
        if not isinstance(self.verification_keys, dict) or any(
            not isinstance(kid, str)
            or not _KID.fullmatch(kid)
            or not isinstance(key, str)
            or not _KEY.fullmatch(key)
            for kid, key in self.verification_keys.items()
        ):
            raise ValueError("worker_protocol needs valid key IDs and 32-byte hex keys")
        if not isinstance(self.signing_kid, str) or (
            self.signing_kid and self.signing_kid not in self.verification_keys
        ):
            raise ValueError("worker_protocol.signing_kid must identify a configured key")
        if self.advertise_v1 and not self.signing_kid:
            raise ValueError("worker_protocol.advertise_v1 requires a signing key")
        if (self.strict_reads or self.strict_checkpoints) and not self.advertise_v1:
            raise ValueError("Strict Worker protocol switches require advertise_v1")

    def _mac(self, kid: str, binding: tuple[str, int, str, str, str]) -> str:
        message = json.dumps(("v1", kid, *binding), ensure_ascii=False, separators=(",", ":"))
        return hmac.new(
            bytes.fromhex(self.verification_keys[kid]), message.encode(), hashlib.sha256
        ).hexdigest()

    def sign(self, binding: tuple[str, int, str, str, str]) -> str:
        kid = self.signing_kid
        return f"v1.{kid}.{self._mac(kid, binding)}"

    def verifies(self, proof: str, binding: tuple[str, int, str, str, str]) -> bool:
        match = _PROOF.fullmatch(proof)
        if match is None:
            return False
        kid, mac = match.groups()
        return kid in self.verification_keys and hmac.compare_digest(mac, self._mac(kid, binding))

    def _claim_capabilities(self, domain: str, offered: list[str]) -> set[str]:
        if not self.advertise_v1:
            return set()
        if domain == "ai":
            return WORKER_PROTOCOL_CAPABILITIES.intersection(offered)
        if domain in {"api", "ui"} and LEASE_PROOF_CAPABILITY in offered:
            return {LEASE_PROOF_CAPABILITY}
        return set()

    def requires_claim_identity(self, domain: str, offered: list[str]) -> bool:
        return (
            (domain in {"ai", "api", "ui"} and self.strict_reads)
            or (domain == "ai" and self.strict_checkpoints)
            or bool(self._claim_capabilities(domain, offered))
        )

    def claim_fields(
        self, capabilities: list[str], binding: tuple[str, int, str, str, str]
    ) -> dict[str, Any]:
        negotiated = self._claim_capabilities(binding[0], capabilities)
        fields: dict[str, Any] = {}
        if LEASE_PROOF_CAPABILITY in negotiated:
            fields["leaseProof"] = self.sign(binding)
        if CHECKPOINT_CAPABILITY in negotiated:
            fields["checkpointDeliveryVersion"] = 1
        if HEARTBEAT_ACK_CAPABILITY in negotiated:
            fields["heartbeatAckVersion"] = 1
        return fields
