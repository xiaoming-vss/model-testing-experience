"""Review an adopted verification draft without importing or moving a case."""

# transaction-bound: lock adopted lineage and live case, then write the decision atomically.

from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from testing_agent.core.errors import AppError, ErrBadRequest, ErrNotFound, dynamic_error
from testing_agent.domain.generation_chain import HISTORICAL_TEST_STAGE
from testing_agent.domain.generation_root_fingerprints import IncompleteRootInput
from testing_agent.domain.generation_source_closure import SourceClosureError
from testing_agent.domain.historical_test_case_artifacts import (
    validate_drafts,
    validate_verification_run_input,
    validate_verification_run_output,
)
from testing_agent.domain.request_identity import request_signature
from testing_agent.models.function_test_case import FunctionTestCase
from testing_agent.models.function_test_suite import FunctionTestSuite
from testing_agent.models.generation_candidates import AiGenerationReviewReceipt as Review
from testing_agent.models.requirement import Requirement
from testing_agent.models.sprint import Sprint
from testing_agent.repositories.generation_candidate_storage import candidate_stage_scope
from testing_agent.schemas.generation_candidates import HistoryDraftDecision, HistoryDraftReceipt
from testing_agent.services.generation_application_scope import GenerationApplicationScope
from testing_agent.services.generation_chain import GenerationChainService
from testing_agent.services.generation_current_import_source import lock_history_review_source
from testing_agent.services.generation_document_preparation import (
    lock_prepared_requirement_root,
    prepare_requirement_document,
)
from testing_agent.services.generation_source_errors import closure_error, source_error
from testing_agent.services.historical_test_case_inputs import freeze_historical_case


def _receipt(row: Review) -> HistoryDraftReceipt:
    return HistoryDraftReceipt(
        case_id=row.comment or "",
        action="apply" if row.decision == "case_applied" else "keep",
        result_snapshot_id=row.result_snapshot_id or "",
    )


class HistoryDraftReview:
    def __init__(self, chain: GenerationChainService):
        self.chain = chain
        self.session = chain.tasks.session

    async def list_decisions(
        self, requirement_id: str, candidate_id: str, actor: str
    ) -> list[HistoryDraftReceipt]:
        await self.chain.scope(requirement_id, actor)
        stage = await candidate_stage_scope(
            self.session,
            requirement_id=requirement_id,
            kind="requirement_analysis",
            stage=HISTORICAL_TEST_STAGE,
        )
        if not stage:
            raise ErrNotFound()
        rows = await self.session.scalars(
            select(Review).where(
                Review.stage_id == stage[1],
                Review.candidate_id == candidate_id,
                Review.decision.in_(("case_applied", "case_kept")),
            )
        )
        return [_receipt(row) for row in rows]

    async def decide(
        self, requirement_id: str, candidate_id: str, actor: str, body: HistoryDraftDecision
    ) -> HistoryDraftReceipt:
        try:
            receipt = await self._write(requirement_id, candidate_id, actor, body)
            await self.session.commit()
            return receipt
        except SourceClosureError as exc:
            await self.session.rollback()
            raise closure_error(exc) from exc
        except IncompleteRootInput as exc:
            await self.session.rollback()
            raise source_error("source_unknown") from exc
        except IntegrityError as exc:
            await self.session.rollback()
            raise AppError(409, "用例标题重复或草稿已处理，请刷新后重试", 409) from exc
        except Exception:
            await self.session.rollback()
            raise

    async def _write(
        self, requirement_id: str, candidate_id: str, actor: str, body: HistoryDraftDecision
    ) -> HistoryDraftReceipt:
        scope = GenerationApplicationScope(self.chain, action="write")
        parent = await scope.authorize(requirement_id, actor)
        await self.session.rollback()
        if self.chain.files is None:
            raise dynamic_error(ErrBadRequest, "需求文件存储不可用")
        prepared = await prepare_requirement_document(
            self.session, requirement_id=requirement_id, files=self.chain.files
        )
        await self.session.rollback()
        await scope.lock_parents(requirement_id, actor, parent)
        root = await lock_prepared_requirement_root(self.session, prepared=prepared)
        source = await lock_history_review_source(
            self.session,
            requirement_id=requirement_id,
            expected_current_token=body.current_token,
            current_root_hashes={root.key: root.content_hash},
        )
        if source.candidate_id != candidate_id:
            raise source_error("concurrent_change")
        try:
            frozen = validate_verification_run_input(
                source.source_snapshot["source"]["sourceContent"]
            )
            result = validate_verification_run_output(source.content, frozen)
            draft = next(d for d in result.get("drafts", []) if d["caseId"] == body.case_id)
            old = frozen["fullCases"][body.case_id]
            if old["caseSnapshotId"] != body.case_snapshot_id or (
                body.action == "keep" and body.edited
            ):
                raise ValueError
            if body.edited:
                draft = {"caseId": body.case_id, **body.edited.model_dump()}
                validate_drafts([draft], {body.case_id: old})
        except (KeyError, StopIteration, TypeError, ValueError) as exc:
            raise dynamic_error(
                ErrBadRequest, "草稿已失效或修改内容不完整，请检查标题、前置条件和步骤"
            ) from exc
        request_id = request_signature(
            "history-case-review", {"candidate": candidate_id, "case": body.case_id}
        )
        signature = request_signature("history-case-decision", body.model_dump())
        prior = await self.session.scalar(
            select(Review).where(Review.request_id == request_id).with_for_update()
        )
        if prior:
            if prior.request_fingerprint != signature or prior.actor_id != actor:
                raise AppError(409, "该草稿已处理，请刷新查看", 409)
            return _receipt(prior)
        case = await self.session.scalar(
            select(FunctionTestCase)
            .join(FunctionTestSuite, FunctionTestCase.suite_id == FunctionTestSuite.suite_id)
            .join(Requirement, Requirement.requirement_id == FunctionTestSuite.requirement_id)
            .join(Sprint, Sprint.sprint_id == Requirement.sprint_id)
            .where(
                FunctionTestCase.case_id == body.case_id,
                FunctionTestSuite.requirement_id == old["requirementId"],
                Sprint.project_id == parent.project_id,
            )
            .execution_options(populate_existing=True)
            .with_for_update()
        )
        if (
            case is None
            or case.invalidated_at
            or freeze_historical_case(case, old["requirementId"]) != old
        ):
            raise AppError(409, "正式用例已修改、失效或移除，请重新核验", 409)
        if body.action == "apply":
            case.title = draft["title"].strip()
            case.module = draft["module"].strip()
            case.content_json = {"preconditions": draft["preconditions"], "steps": draft["steps"]}
        row = Review(
            receipt_id=uuid4().hex,
            request_id=request_id,
            request_fingerprint=signature,
            stage_id=source.stage_id,
            candidate_id=candidate_id,
            attempt_id=source.source_attempt_id,
            actor_id=actor,
            decision="case_applied" if body.action == "apply" else "case_kept",
            comment=case.case_id,
            result_content_token=body.current_token,
            result_snapshot_id=freeze_historical_case(case, old["requirementId"])["caseSnapshotId"],
        )
        self.session.add(row)
        return _receipt(row)
