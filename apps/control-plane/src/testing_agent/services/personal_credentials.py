"""Deliver provider credentials only from a caller's own authorized connection."""

import hmac
import json
import secrets
from typing import TypeGuard

from testing_agent.core.enums import ConnectionStatus
from testing_agent.core.errors import (
    ErrIntegrationConnectionAuthFailed,
    ErrNotFound,
    dynamic_error,
)
from testing_agent.models.integration_connection import IntegrationConnection
from testing_agent.services.connection_security import connection_security_flags
from testing_agent.services.integration_credentials import IntegrationCredentialCipher

_CONNECTION_STAMP_KEY = secrets.token_bytes(32)


def gitlab_connection_stamp(connection: IntegrationConnection) -> bytes:
    """Compare the inspected GitLab authorization within this process only."""
    state = (
        connection.id,
        connection.connection_id,
        connection.user_id,
        connection.project_id,
        connection.provider,
        connection.base_url,
        connection.auth_type,
        connection.status,
        connection.access_token,
        connection_security_flags(connection.extra_json),
        connection.updated_at.isoformat() if connection.updated_at else None,
    )
    return hmac.digest(_CONNECTION_STAMP_KEY, json.dumps(state).encode(), "sha256")


def has_mcp_token(connection: IntegrationConnection | None) -> TypeGuard[IntegrationConnection]:
    """The one active, non-empty personal MCP token predicate."""
    return bool(
        connection is not None
        and connection.status == ConnectionStatus.ACTIVE.value
        and (connection.secret_json or {}).get("token")
    )


class PersonalCredentialAccess:
    def __init__(self, cipher: IntegrationCredentialCipher | None) -> None:
        self.cipher = cipher

    def _require_owner(
        self, connection: IntegrationConnection, user_id: str, provider: str, project_id: str
    ) -> None:
        if (
            not user_id
            or connection.user_id != user_id
            or connection.provider != provider
            or connection.project_id not in ("", project_id)
        ):
            raise ErrNotFound()
        if connection.status != ConnectionStatus.ACTIVE.value:
            raise ErrIntegrationConnectionAuthFailed()

    def _decrypt(self, ciphertext: object) -> str:
        if not isinstance(ciphertext, str) or not ciphertext:
            raise ErrIntegrationConnectionAuthFailed()
        if self.cipher is None:
            raise RuntimeError("未配置集成凭据加密器")
        try:
            return self.cipher.decrypt(ciphertext)
        except ValueError as exc:
            raise dynamic_error(
                ErrIntegrationConnectionAuthFailed, "集成凭据解密失败,请重新授权该连接"
            ) from exc

    def gitlab_token(
        self, connection: IntegrationConnection, *, user_id: str, project_id: str
    ) -> str:
        """Deliver the selected owner's PAT after the resource query authorizes it.

        The existing standalone GitLab query permits omitted project scope;
        preserve that behavior for the owner's selected connection. A supplied
        project must still match, and no role bypass grants another owner's PAT.
        """
        self._require_owner(connection, user_id, "gitlab", project_id or connection.project_id)
        return self._decrypt(connection.access_token)

    def mcp_token(
        self,
        connection: IntegrationConnection,
        *,
        user_id: str,
        project_id: str,
    ) -> str:
        """Read a token from a current, caller-owned connection.

        The caller obtains the row through an authorized query, refreshing or
        locking it when its operation requires current state. This method checks
        ownership and scope again before decrypting; it neither queries nor
        commits, so it can also be used inside the caller's locked transaction.
        Project roles, shared-service selection and instance checks remain with
        their business operation. No administrator bypass grants another token.
        """
        self._require_owner(connection, user_id, "mcp", project_id)
        return self._decrypt((connection.secret_json or {}).get("token"))
