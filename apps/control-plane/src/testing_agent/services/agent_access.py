from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import secrets
from datetime import UTC, datetime, timedelta

# transaction-bound: count failed inspections even when the subsequent device lookup fails.
from sqlalchemy.exc import IntegrityError

from testing_agent.core.config import Settings
from testing_agent.core.enums import AccountStatus
from testing_agent.core.errors import (
    ErrBadRequest,
    ErrForbidden,
    ErrNotFound,
    ErrTooManyLoginAttempts,
    ErrUnauthorized,
)
from testing_agent.core.http_diagnostics import safe_exception_trace
from testing_agent.core.sid import new_id
from testing_agent.core.utc import as_utc
from testing_agent.domain.project_policy import ProjectAction
from testing_agent.models.agent import AgentAction, AgentDevice, AgentGrant
from testing_agent.repositories.agent import AgentRepository
from testing_agent.repositories.project import ProjectRepository
from testing_agent.schemas.agent import Approve, Deny, Device, Pair, Pat
from testing_agent.services.project import ProjectService


def now():
    return datetime.now(UTC)


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def project_action(operation: str) -> ProjectAction:
    if operation in {"sprint:create", "requirement:create"}:
        return "write"
    if operation in {
        "generation:run",
        "generation:cancel",
        "generation:external",
        "generation:self-check",
    }:
        return "execute"
    return "project_read" if operation == "project:read" else "read"


class AgentAccess:
    def __init__(self, repo: AgentRepository, settings: Settings):
        self.repo = repo
        self.settings = settings
        self.projects = ProjectService(ProjectRepository(repo.session))

    def enabled(self):
        if not self.settings.agent_origin:
            raise ErrNotFound()

    def short_hash(self, code: str) -> str:
        return hmac.new(
            self.settings.jwt_key.encode(), ("agent:" + code.strip().upper()).encode(), "sha256"
        ).hexdigest()

    async def account(self, uid: str, version: int | None = None):
        user = await self.repo.account(uid)
        if (
            not user
            or user.status != AccountStatus.ACTIVE
            or user.must_change_password
            or (version is not None and user.token_version != version)
        ):
            raise ErrUnauthorized()
        return user

    async def check_pairs(self, uid: str, pairs: list[Pair]):
        for pid, action in {(p.project_id, project_action(p.operation)) for p in pairs}:
            project = await self.projects.get_accessible_entity(uid, pid, action=action)
            if project.project_id != pid:
                raise ErrNotFound()

    async def _count_attempt(self, subject: str, method: str, maximum: int) -> None:
        await self.repo.throttle(digest(subject)[:40], method, maximum, now())
        try:
            await self.repo.commit()
        except IntegrityError as exc:
            await self.repo.rollback()
            raise ErrTooManyLoginAttempts() from exc

    async def start(self, body: Device, ip: str):
        self.enabled()
        await self._count_attempt(ip, "agent_device", 20)
        secret = secrets.token_urlsafe(32)
        code = secrets.token_hex(5).upper()
        self.repo.add(
            AgentDevice(
                request_id=new_id(),
                device_hash=digest(secret),
                code_hash=self.short_hash(code),
                client=body.client_name,
                operations=body.operations,
                state="pending",
                expires_at=now() + timedelta(minutes=10),
                next_poll=now(),
            )
        )
        await self.repo.commit()
        return dict(
            deviceCode=secret,
            userCode=code,
            expiresIn=600,
            interval=5,
            verificationUri=self.settings.agent_origin + "/agent-hub/authorize",
        )

    async def inspect(self, uid: str, code: str):
        self.enabled()
        await self._count_attempt(uid, "agent_inspect", 10)
        row = await self.repo.device(code=self.short_hash(code))
        if not row or row.state != "pending" or as_utc(row.expires_at) <= now():
            raise ErrNotFound()
        return dict(
            requestId=row.request_id,
            clientName=row.client,
            operations=row.operations,
            expiresAt=as_utc(row.expires_at),
        )

    async def decide(self, uid: str, body: Approve | Deny):
        self.enabled()
        row = await self.repo.device(request_id=body.request_id)
        if not row or row.state != "pending":
            raise ErrNotFound()
        state = "denied"
        if isinstance(body, Approve):
            if not now() < body.expires_at <= now() + timedelta(hours=24) or any(
                p.operation not in row.operations for p in body.pairs
            ):
                raise ErrBadRequest()
            await self.check_pairs(uid, body.pairs)
            row.approver = uid
            row.version = (await self.account(uid)).token_version
            row.pairs = [p.model_dump(by_alias=True) for p in body.pairs]
            row.grant_expiry = as_utc(body.expires_at)
            state = "approved"
        if not await self.repo.transition(row, state, now()):
            raise ErrNotFound()
        self.repo.event(uid, "device." + state)
        await self.repo.commit()
        return dict(state=state)

    async def exchange(self, code: str):
        self.enabled()
        row = await self.repo.device(secret=digest(code))
        if not row or row.state == "consumed" or as_utc(row.expires_at) <= now():
            raise ErrUnauthorized()
        if row.state == "denied":
            raise ErrForbidden()
        if as_utc(row.next_poll) > now():
            return dict(state="slow_down", interval=10)
        if row.state == "pending":
            row.next_poll = now() + timedelta(seconds=5)
            await self.repo.commit()
            return dict(state="pending", interval=5)
        if not row.approver or not row.grant_expiry or not row.pairs or row.state != "approved":
            raise ErrUnauthorized()
        if not await self.repo.transition(row, "consumed", now()):
            raise ErrUnauthorized()
        return await self.issue(
            row.approver,
            row.client,
            [Pair.model_validate(p) for p in row.pairs],
            as_utc(row.grant_expiry),
            "device",
            row.version,
        )

    async def pat(self, uid: str, body: Pat):
        self.enabled()
        if body.expires_at > now() + timedelta(days=30):
            raise ErrBadRequest()
        return await self.issue(uid, body.name, body.pairs, as_utc(body.expires_at), "pat")

    async def issue(
        self,
        uid: str,
        name: str,
        pairs: list[Pair],
        expiry: datetime,
        kind: str,
        version: int | None = None,
    ):
        if expiry <= now():
            raise ErrBadRequest()
        user = await self.account(uid, version)
        await self.check_pairs(uid, pairs)
        token = f"mtx_{kind}_" + secrets.token_urlsafe(32)
        gid = new_id()
        self.repo.add(
            AgentGrant(
                grant_id=gid,
                user_id=uid,
                digest=digest(token),
                version=user.token_version,
                kind=kind,
                name=name,
                expires_at=expiry,
            )
        )
        await self.repo.flush()
        self.repo.add_all(
            [
                AgentAction(grant_id=gid, project_id=p.project_id, operation=p.operation)
                for p in pairs
            ]
        )
        self.repo.event(uid, "issue." + kind, gid)
        await self.repo.commit()
        data = dict(grantId=gid, expiresAt=expiry)
        data["pat" if kind == "pat" else "accessToken"] = token
        if kind == "device":
            data["state"] = "issued"
        return data

    async def authenticate(self, header: str) -> AgentGrant:
        if not header.startswith("Bearer mtx_"):
            raise ErrUnauthorized()
        grant = await self.repo.grant(digest=digest(header[7:]))
        if not grant or grant.revoked_at or as_utc(grant.expires_at) <= now():
            raise ErrUnauthorized()
        await self.account(grant.user_id, grant.version)
        return grant

    async def revoke(self, uid: str, gid: str):
        grant = await self.repo.grant(grant_id=gid)
        if not grant or grant.user_id != uid:
            raise ErrNotFound()
        if not grant.revoked_at:
            grant.revoked_at = now()
            self.repo.event(uid, "revoke", gid)
            await self.repo.commit()
        return dict(revokedAt=as_utc(grant.revoked_at))

    async def history(self, uid: str, page: int, audit: bool):
        if audit:
            rows = await self.repo.audit(uid, page, now())
            items = [
                dict(
                    eventId=r.event_id,
                    grantId=r.grant_id,
                    operation=r.operation,
                    outcome=r.outcome,
                    createdAt=as_utc(r.created_at),
                )
                for r in rows[:20]
            ]
            return dict(items=items, hasMore=len(rows) > 20)
        grants = await self.repo.grants(uid, page)
        actions = await self.repo.actions([g.grant_id for g in grants[:20]])
        user = await self.account(uid)
        visible = {
            p["projectId"]: p["permissions"] for p in (await self.projects.list(uid))["items"]
        }
        result = []
        for g in grants[:20]:
            active = (
                g.version == user.token_version
                and not g.revoked_at
                and as_utc(g.expires_at) > now()
            )
            pairs = [
                dict(
                    projectId=a.project_id,
                    operation=a.operation,
                    effective=bool(
                        active and project_action(a.operation) in visible.get(a.project_id, [])
                    ),
                )
                for a in actions
                if a.grant_id == g.grant_id
            ]
            result.append(
                dict(
                    grantId=g.grant_id,
                    name=g.name,
                    kind=g.kind,
                    pairs=pairs,
                    active=active,
                    expiresAt=as_utc(g.expires_at),
                    revokedAt=as_utc(g.revoked_at),
                    lastUsedAt=as_utc(g.last_used_at),
                )
            )
        return dict(
            items=result, hasMore=len(grants) > 20, enabled=bool(self.settings.agent_origin)
        )


async def monitor_agent_history(factory):
    while True:
        try:
            async with factory() as session:
                await AgentRepository(session).cleanup(now())
                await session.commit()
        except Exception as exc:
            logging.getLogger(__name__).error(
                "Agent retention failed (%s): %s", type(exc).__name__, safe_exception_trace(exc)
            )
        await asyncio.sleep(3600)
