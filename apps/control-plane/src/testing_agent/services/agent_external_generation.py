"""Signed external work packets and transactional function candidate submission."""

import asyncio
import hashlib
import hmac
import json
import secrets

from testing_agent.core.errors import ErrBadRequest, ErrNotFound
from testing_agent.db.savepoint import ensure_outer_transaction
from testing_agent.domain.generation_content_hash import generation_content_hash
from testing_agent.domain.generation_root_fingerprints import IncompleteRootInput
from testing_agent.domain.generation_source_closure import SourceClosureError
from testing_agent.models.agent import AgentGenerationRun
from testing_agent.repositories.agent_reviews import AgentReviews
from testing_agent.repositories.generation_candidate_storage import (
    candidate_stage_scope,
    lock_stage_content,
)
from testing_agent.schemas.agent_generation import ExternalSubmission
from testing_agent.schemas.generation_candidates import CandidateRunRequest
from testing_agent.services.agent_external_rules import encode, external_rules, validate_external
from testing_agent.services.agent_platform_generation import (
    AgentGenerationAccess,
    ExternalInputError,
)
from testing_agent.services.agent_review_view import view
from testing_agent.services.generation_application_scope import GenerationApplicationScope
from testing_agent.services.generation_candidate_completion import publish_candidate_attempt
from testing_agent.services.generation_candidate_dispatch import resolve_candidate_snapshot
from testing_agent.services.generation_document_preparation import (
    lock_prepared_requirement_root,
    prepare_requirement_document,
)
from testing_agent.services.stage_storage import DirectStageStorage


class ExternalGeneration(AgentGenerationAccess):
    async def execute(
        self,
        header: str,
        rid: str,
        stage: str,
        submission: ExternalSubmission | None = None,
        *,
        revision: tuple[str, str] | None = None,
    ):
        command = "external.submit" if submission else "external.prepare"
        if revision:
            command = "review.submit" if submission else "review.prepare"
        async with self.authorized(header, command) as grant:
            uid, gid = grant.user_id, grant.grant_id
            parent = await self.functional_permissions(uid, gid, rid, stage, review=bool(revision))
            await self.repo.rollback()
            if not self.chain.files:
                raise ErrBadRequest()
            skill, instructions, schema, digest = await asyncio.to_thread(external_rules, stage)
            session = self.repo.session
            try:
                prepared = await prepare_requirement_document(
                    session, requirement_id=rid, files=self.chain.files
                )
                await session.rollback()
                await session.run_sync(ensure_outer_transaction, write=True)
                grant = await self.access.authenticate(header)
                if (uid, gid) != (
                    grant.user_id,
                    grant.grant_id,
                ) or await self.functional_permissions(
                    uid, gid, rid, stage, review=bool(revision)
                ) != parent:
                    raise ErrNotFound()
                scope = GenerationApplicationScope(self.chain, action="execute")
                await scope.lock_parents(rid, uid, parent)
                target = await candidate_stage_scope(
                    session, requirement_id=rid, kind="function", stage=stage
                )
                if not target:
                    raise ErrNotFound()
                chain_id, stage_id, task = target
                storage = DirectStageStorage(session)
                slot = await storage.lock_stage(stage_id)
                if submission:
                    previous = await self.runs.submitted(submission.attempt_id)
                    if previous:
                        metadata = (previous.input_snapshot_json or {}).get("external") or {}
                        if (
                            previous.stage_id != stage_id
                            or previous.requested_by != uid
                            or metadata.get("grantId") != gid
                            or (metadata.get("parentId"), metadata.get("parentSnapshot"))
                            != (revision or (None, None))
                        ):
                            raise ErrNotFound()
                        if (
                            metadata["contentHash"]
                            != hashlib.sha256(submission.content.encode()).hexdigest()
                        ):
                            raise ExternalInputError(409, "attempt_content_changed", 409)
                        return await self.receipt(grant, chain_id, previous, True, command)
                if slot.active_attempt_id:
                    raise ExternalInputError(409, "stage_active", 409)
                root = await lock_prepared_requirement_root(session, prepared=prepared)
                snapshot = await resolve_candidate_snapshot(
                    session,
                    task=task,
                    kind="function",
                    stage=stage,
                    request=CandidateRunRequest(connection_id="external"),
                    source=dict(
                        taskId=task.task_id,
                        taskType=task.task_type,
                        name=task.name,
                        projectId=task.project_id,
                        sprintId=task.sprint_id,
                        requirementId=rid,
                        sourceType="requirement",
                        instruction="",
                        generationChainManaged=True,
                    ),
                    current_root_hashes={root.key: root.content_hash},
                    direct_roots=(root,),
                )
            except (IncompleteRootInput, SourceClosureError) as exc:
                raise ExternalInputError(409, "upstream_unavailable", 409) from exc
            current = await lock_stage_content(session, chain_id=chain_id, stage_id=stage_id)
            review_input = None
            check = None
            if revision:
                reviews = AgentReviews(session)
                original = await reviews.candidate(chain_id, stage_id, *revision)
                check = await reviews.check(original, lock=True)
                state = view(original, check)
                if state.state != "ready" or not check:
                    raise ExternalInputError(409, "review_" + state.state, 409)
                if (
                    not original.lineage_hash
                    or original.lineage_hash != snapshot["candidateInput"]["lineageHash"]
                ):
                    raise ExternalInputError(409, "upstream_changed", 409)
                review_input = dict(
                    parent=original.content,
                    format=original.format,
                    check=state.model_dump(by_alias=True),
                )
            nonce = submission.attempt_id[:32] if submission else secrets.token_hex(16)
            binding = encode(
                [
                    "external-v1",
                    *([review_input] if review_input else []),
                    nonce,
                    uid,
                    gid,
                    parent.project_id,
                    rid,
                    stage_id,
                    slot.current_attempt_id,
                    current.content_token if current else None,
                    stage,
                    digest,
                    snapshot,
                ]
            )
            attempt_id = (
                nonce
                + hmac.new(
                    self.access.settings.jwt_key.encode(), binding.encode(), "sha256"
                ).hexdigest()[:32]
            )
            if not submission:
                config = snapshot["config"]
                inputs = {"material": json.loads(snapshot["source"]["sourceContent"])}
                for key in (
                    "requirementAnalysis",
                    "caseNames",
                    "historyCasePlanning",
                    "adoptedFeedback",
                ):
                    if key in config:
                        inputs[key] = config[key]
                if review_input:
                    inputs["revision"] = review_input
                # Discard any transient freezes performed while resolving sources.
                await session.rollback()
                grant = await self.access.authenticate(header)
                if (
                    await self.functional_permissions(uid, gid, rid, stage, review=bool(revision))
                    != parent
                ):
                    raise ErrNotFound()
                self.audit(grant, command)
                await self.repo.commit()
                return dict(
                    attemptId=attempt_id,
                    requirementId=rid,
                    stage=stage,
                    skill=skill,
                    rulesHash=digest,
                    instructions=instructions,
                    outputSchema=encode(schema),
                    inputs=encode(inputs),
                )
            if not hmac.compare_digest(submission.attempt_id, attempt_id):
                raise ExternalInputError(409, "stale_or_foreign_packet", 409)
            content, fmt = await validate_external(stage, submission.content, snapshot, schema)
            snapshot["external"] = dict(
                grantId=gid,
                skill=skill,
                rulesHash=digest,
                contentHash=hashlib.sha256(submission.content.encode()).hexdigest(),
            )
            if revision and check and review_input:
                if generation_content_hash(content, fmt) == original.content_hash:
                    raise ExternalInputError(409, "unchanged_revision", 409)
                snapshot["external"].update(
                    parentId=revision[0],
                    parentSnapshot=revision[1],
                    round=state.round + 1,
                    check=review_input["check"],
                )
            attempt = await storage.record_external(
                slot,
                attempt_id=attempt_id,
                actor_id=uid,
                snapshot=snapshot,
                content=content,
                output_format=fmt,
            )
            await publish_candidate_attempt(
                session,
                stage=slot,
                attempt=attempt,
                external_parent=revision[0] if revision else None,
            )
            self.repo.add(AgentGenerationRun(attempt_id=attempt.id, grant_id=gid))
            return await self.receipt(grant, chain_id, attempt, False, command, check)

    async def receipt(self, grant, chain_id, attempt, replayed, command, check=None):
        candidate_id = await self.runs.candidate(chain_id, attempt)
        if not candidate_id:
            raise ExternalInputError(409, "candidate_changed", 409)
        result = dict(attemptId=attempt.id, candidateId=candidate_id, replayed=replayed)
        if check:
            check.child_id = candidate_id
        self.audit(grant, command)
        await self.repo.commit()
        return result
