"""Project-authorized creation. Business rows, receipt and success audit commit together."""

import asyncio
import hashlib
import hmac
import html
import json
from datetime import datetime

from pydantic import ValidationError

# transaction-bound: roll back both the creation and its receipt on a concurrent unique conflict.
from sqlalchemy.exc import IntegrityError

from testing_agent.core.errors import AppError, ErrNotFound
from testing_agent.models.agent import AgentCreationReceipt, AgentGrant
from testing_agent.schemas.agent_creation import CreateRequest, PreviewRequest, RequirementDraft
from testing_agent.schemas.requirement import CreateRequirementRequest
from testing_agent.schemas.sprint import CreateSprintRequest
from testing_agent.schemas.stored_file import FileUploadRequest
from testing_agent.services.agent_access import AgentAccess, now
from testing_agent.services.generation_artifact_validation import strict_json_object
from testing_agent.services.project_access import lock_project_access
from testing_agent.services.requirement import RequirementService


def document_bytes(text: str) -> bytes:
    return ("<p>" + html.escape(text).replace("\n", "<br>") + "</p>").encode()


def parse_draft(kind: str, raw: str) -> tuple[CreateSprintRequest | RequirementDraft, str, str]:
    draft: CreateSprintRequest | RequirementDraft
    try:
        obj = strict_json_object(raw)
        if kind == "sprint":
            if obj.keys() - {"name", "description", "startTime", "endTime"} or not all(
                isinstance(v, str) for v in obj.values()
            ):
                raise ValueError
            # Pydantic also accepts epoch strings, which omit the user's time zone.
            for field in ("startTime", "endTime"):
                if datetime.fromisoformat(obj.get(field, "")).tzinfo is None:
                    raise ValueError
            draft = CreateSprintRequest.model_validate(obj)
            draft.name = draft.name.strip()
            if not 1 <= len(draft.name) <= 100 or len(draft.description) > 512:
                raise ValueError
            dates = f"{draft.start_time.isoformat()} → {draft.end_time.isoformat()}"
            summary = f"{dates} {draft.description}".rstrip()
        else:
            draft = RequirementDraft.model_validate(obj)
            if "documentContent" in obj and not draft.document_content.strip():
                raise ValueError
            text = draft.document_content
            if text and len(document_bytes(text)) > 1024 * 1024:
                raise ValueError
            summary = f"richtext · {len(text)} 字符 · {text[:120]}" if text else "无需求正文"
        if any(ord(c) < 32 for c in draft.name) or any(
            "\x00" in v for v in obj.values() if isinstance(v, str)
        ):
            raise ValueError
        canonical = json.dumps(
            draft.model_dump(mode="json"), sort_keys=True, ensure_ascii=False
        ).encode()
        return draft, summary, hashlib.sha256(canonical).hexdigest()
    except (ValidationError, ValueError, AppError, RecursionError) as exc:
        raise AppError(400, "invalid_creation_input", 400) from exc


class AgentCreation:
    def __init__(self, access: AgentAccess, requirements: RequirementService):
        self.access = access
        self.repo = access.repo
        self.requirements = requirements
        self.sprints = requirements.sprints

    async def authorize(self, grant: AgentGrant, kind: str, parent: str) -> str:
        pid = parent
        if kind == "requirement":
            sprint = await self.sprints.sprints.get_active_by_id(parent)
            if not sprint or sprint.sprint_id != parent:
                raise ErrNotFound()
            pid = sprint.project_id
        pairs = await self.repo.actions([grant.grant_id])
        if not any(p.project_id == pid and p.operation == kind + ":create" for p in pairs):
            raise ErrNotFound()
        await lock_project_access(self.repo.session, grant.user_id, pid, "write")
        return pid

    async def check_name(self, kind: str, parent: str, name: str) -> None:
        existing = (
            await self.sprints.sprints.get_active_by_project_and_name(parent, name)
            if kind == "sprint"
            else await self.requirements.requirements.get_active_by_sprint_and_name(parent, name)
        )
        if existing:
            raise AppError(409, "name_conflict", 409)

    async def stage_document(self, uid, pid, text):
        files = self.requirements.files
        data = document_bytes(text)
        ticket = await files.initiate(
            uid,
            FileUploadRequest(
                project_id=pid,
                filename="requirement.html",
                size=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
                purpose="requirement",
            ),
        )
        fid = ticket["fileId"]
        row = await files.get(fid)
        key = row.staging_key
        await self.repo.rollback()
        await asyncio.to_thread(files.storage.write_html, key, data, "requirement.html")
        await files.complete(uid, fid)
        return fid

    def sign(self, binding, expiry):
        return (
            expiry
            + hmac.new(
                self.access.settings.jwt_key.encode(),
                ("create:" + expiry + binding).encode(),
                "sha256",
            ).hexdigest()[:48]
        )

    async def execute(self, header: str, kind: str, parent: str, body: PreviewRequest):
        self.access.enabled()
        grant = await self.access.authenticate(header)
        uid, gid = grant.user_id, grant.grant_id
        commit = isinstance(body, CreateRequest)
        op = kind + (".create" if commit else ".preview")
        try:
            pid = await self.authorize(grant, kind, parent)
            draft, summary, checksum = parse_draft(kind, body.content)
            request_id = str(body.request_id)
            binding = hashlib.sha256(
                json.dumps([gid, kind, pid, parent, request_id, checksum]).encode()
            ).hexdigest()
            result: dict[str, str | bool] = dict(requestId=request_id, projectId=pid)
            if not isinstance(body, CreateRequest):
                await self.check_name(kind, parent, draft.name)
                expiry = f"{int(now().timestamp()) + 600:016x}"
                result.update(
                    parentId=parent,
                    name=draft.name,
                    summary=summary,
                    previewToken=self.sign(binding, expiry),
                )
            else:
                exp = body.preview_token[:16]
                if not hmac.compare_digest(self.sign(binding, exp), body.preview_token):
                    raise AppError(409, "preview_mismatch", 409)
                key = (gid, request_id)
                receipt = await self.repo.session.get(AgentCreationReceipt, key)
                fid = ""
                if not receipt:
                    if int(exp, 16) <= now().timestamp():
                        raise AppError(409, "preview_expired", 409)
                    await self.check_name(kind, parent, draft.name)
                    if isinstance(draft, RequirementDraft) and draft.document_content:
                        fid = await self.stage_document(uid, pid, draft.document_content)
                        grant = await self.access.authenticate(header)
                        current = await self.authorize(grant, kind, parent)
                        if (
                            current != pid
                            or grant.grant_id != gid
                            or int(exp, 16) <= now().timestamp()
                        ):
                            raise AppError(409, "preview_mismatch", 409)
                        receipt = await self.repo.session.get(AgentCreationReceipt, key)
                if receipt:
                    if receipt.binding != binding:
                        raise AppError(409, "request_conflict", 409)
                    resource_id = receipt.resource_id
                else:
                    if isinstance(draft, RequirementDraft):
                        row = await self.requirements.stage_create(
                            uid,
                            parent,
                            CreateRequirementRequest(name=draft.name, document_file_id=fid),
                        )
                        resource_id = row.requirement_id
                    else:
                        sprint = await self.sprints.stage_create(uid, parent, draft)
                        resource_id = sprint.sprint_id
                    self.repo.add(
                        AgentCreationReceipt(
                            grant_id=gid,
                            request_id=request_id,
                            binding=binding,
                            resource_id=resource_id,
                        )
                    )
                result.update(
                    replayed=bool(receipt),
                    sprintId=parent if kind == "requirement" else resource_id,
                )
                if kind == "requirement":
                    result["requirementId"] = resource_id
            grant.last_used_at = now()
            self.repo.event(uid, op, gid)
            await self.repo.commit()
            return result
        except (AppError, IntegrityError) as exc:
            await self.repo.rollback()
            err = exc if isinstance(exc, AppError) else AppError(409, "creation_conflict", 409)
            if err.code in (2102, 2202):
                err = AppError(409, "name_conflict", 409)
            if err.http_code in (403, 404):
                err = ErrNotFound()
            self.repo.event(uid, op, gid, err.code)
            await self.repo.commit()
            raise err from None
