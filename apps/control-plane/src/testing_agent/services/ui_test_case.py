from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError

# transaction-bound: translate unique constraint violations at the library commit boundary.
from sqlalchemy.exc import IntegrityError

from testing_agent.core.errors import (
    ErrBadRequest,
    ErrNotFound,
    ErrUiCaseImportInvalid,
    dynamic_error,
)
from testing_agent.core.sid import new_id
from testing_agent.domain.ui_completion import compile_case
from testing_agent.domain.ui_coverage import function_case_sync_hash
from testing_agent.domain.ui_missing_fields import require_complete_ui_steps
from testing_agent.domain.ui_step_extract import normalize_save_to
from testing_agent.domain.ui_variable_template import TOKEN_PATTERN, validate_step_variables
from testing_agent.models import UiCaseFunctionLink
from testing_agent.models.ui_test_case import UiTestCase
from testing_agent.repositories.ui_test_case import UiTestCaseRepository
from testing_agent.schemas.ui_test_case import (
    UiCaseDetailResponse,
    UiCaseRequest,
    UiLinkCreate,
    UiLinkPatch,
)
from testing_agent.services.case_lifecycle import (
    batch_set_invalidated,
)
from testing_agent.services.common import apply_patch, dump
from testing_agent.services.import_payload import read_import_payload
from testing_agent.services.project_access import (
    ProjectAction,
    lock_project_access,
    require_project_id,
    require_requirement_in_project,
)
from testing_agent.services.resource_deletion import ResourceDeletion, SqlResourceDeletion
from testing_agent.services.ui_test_data import bind_ui_uploads

UI_IMPORT_CASE_FIELDS = {"name", "enabled", "stepsJson", "orderNo"}
UI_IMPORT_STEP_FIELDS = {
    "missingFields",
    "orderNo",
    "stepName",
    "keyword",
    "locatorType",
    "locatorValue",
    "operationValue",
    "comparator",
    "continueOnFailure",
    "enabled",
    "saveTo",
}
UI_IMPORT_LOCATOR_TYPES = {
    "css",
    "xpath",
    "text",
    "placeholder",
    "label",
    "test_id",
    "testid",
    "role",
}
UI_IMPORT_KEYWORDS = {
    "open",
    "reload",
    "click",
    "dblclick",
    "input",
    "clear",
    "press",
    "wait_text",
    "assert_text",
    "assert_visible",
    "assert_hidden",
    "assert_url",
    "screenshot",
    "sleep",
}
UI_IMPORT_COMPARATORS = {"eq", "contains"}
UI_KEYWORDS_REQUIRING_LOCATOR = {
    "click",
    "dblclick",
    "input",
    "clear",
    "press",
    "wait_text",
    "assert_text",
    "assert_visible",
    "assert_hidden",
}
UI_KEYWORDS_WITHOUT_LOCATOR = UI_IMPORT_KEYWORDS - UI_KEYWORDS_REQUIRING_LOCATOR
UI_KEYWORDS_REQUIRING_OPERATION = {
    "open",
    "input",
    "press",
    "wait_text",
    "assert_text",
    "assert_visible",
    "assert_hidden",
    "assert_url",
    "sleep",
}
UI_KEYWORDS_WITHOUT_OPERATION = {"clear", "screenshot"}
UI_KEYWORDS_REQUIRING_COMPARATOR = {"assert_text", "assert_url"}


def ui_import_error(message: str):
    return dynamic_error(ErrUiCaseImportInvalid, message)


def require_non_empty_string(value: Any, field_path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ui_import_error(f"{field_path} 不能为空")
    return value


def require_positive_order(value: Any, field_path: str, expected: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ui_import_error(f"{field_path} 必须是整数")
    if value != expected:
        raise ui_import_error(f"{field_path} 必须为 {expected}")
    return value


def require_boolean(value: Any, field_path: str) -> bool:
    if not isinstance(value, bool):
        raise ui_import_error(f"{field_path} 必须是布尔值")
    return value


def check_ui_import_fields(item: dict[str, Any], allowed: set[str], field_path: str) -> None:
    unknown = sorted(set(item) - allowed)
    if unknown:
        raise ui_import_error(f"{field_path}.{unknown[0]} 字段不支持")


def has_operation_value(step: dict[str, Any]) -> bool:
    value = step.get("operationValue")
    return value is not None and (not isinstance(value, str) or bool(value.strip()))


def require_milliseconds(value: Any, field_path: str) -> None:
    if isinstance(value, bool):
        raise ui_import_error(f"{field_path} 必须是非负毫秒数")
    if isinstance(value, int):
        valid = value >= 0
    elif isinstance(value, str):
        stripped = value.strip()
        # 允许 {{变量}} 模板：执行器渲染后才做正整数校验。
        valid = stripped.isdigit() or bool(TOKEN_PATTERN.search(stripped))
    else:
        valid = False
    if not valid:
        raise ui_import_error(f"{field_path} 必须是非负毫秒数，或使用变量模板")


def validate_ui_import_step(step: Any, case_index: int, step_index: int) -> dict[str, Any]:
    field_path = f"cases[{case_index}].stepsJson[{step_index}]"
    if not isinstance(step, dict):
        raise ui_import_error(f"{field_path} 必须是对象")
    check_ui_import_fields(step, UI_IMPORT_STEP_FIELDS, field_path)
    require_complete_ui_steps([step])
    try:
        validate_step_variables(step)
    except ValueError as exc:
        raise ui_import_error(f"{field_path} {exc}") from exc
    normalized = dict(step)
    normalized.pop("missingFields", None)

    require_positive_order(step.get("orderNo"), f"{field_path}.orderNo", step_index + 1)
    require_non_empty_string(step.get("stepName"), f"{field_path}.stepName")
    keyword = require_non_empty_string(step.get("keyword"), f"{field_path}.keyword").strip()
    if keyword not in UI_IMPORT_KEYWORDS:
        allowed = " | ".join(sorted(UI_IMPORT_KEYWORDS))
        raise ui_import_error(f"{field_path}.keyword 仅支持 {allowed}")

    normalized["continueOnFailure"] = require_boolean(
        step.get("continueOnFailure", False), f"{field_path}.continueOnFailure"
    )
    normalized["enabled"] = require_boolean(step.get("enabled", True), f"{field_path}.enabled")

    locator_type = step.get("locatorType")
    locator_value = step.get("locatorValue")
    if keyword in UI_KEYWORDS_REQUIRING_LOCATOR:
        locator_type = require_non_empty_string(locator_type, f"{field_path}.locatorType").strip()
        if locator_type not in UI_IMPORT_LOCATOR_TYPES:
            allowed = " | ".join(sorted(UI_IMPORT_LOCATOR_TYPES))
            raise ui_import_error(f"{field_path}.locatorType 仅支持 {allowed}")
        require_non_empty_string(locator_value, f"{field_path}.locatorValue")
    elif keyword in UI_KEYWORDS_WITHOUT_LOCATOR and (
        locator_type is not None or locator_value is not None
    ):
        raise ui_import_error(f"{field_path}.{keyword} 不支持 locatorType/locatorValue")

    if keyword in UI_KEYWORDS_REQUIRING_OPERATION:
        if not has_operation_value(step):
            raise ui_import_error(f"{field_path}.operationValue 不能为空")
        if keyword not in {"assert_visible", "assert_hidden", "sleep"}:
            require_non_empty_string(step.get("operationValue"), f"{field_path}.operationValue")
    if keyword in UI_KEYWORDS_WITHOUT_OPERATION and "operationValue" in step:
        raise ui_import_error(f"{field_path}.{keyword} 不支持 operationValue")
    if keyword in {"assert_visible", "assert_hidden", "sleep"}:
        require_milliseconds(step.get("operationValue"), f"{field_path}.operationValue")

    comparator = step.get("comparator")
    if keyword in UI_KEYWORDS_REQUIRING_COMPARATOR:
        comparator = require_non_empty_string(comparator, f"{field_path}.comparator").strip()
        if comparator not in UI_IMPORT_COMPARATORS:
            allowed = " | ".join(sorted(UI_IMPORT_COMPARATORS))
            raise ui_import_error(f"{field_path}.comparator 仅支持 {allowed}")
    elif comparator is not None:
        raise ui_import_error(f"{field_path}.{keyword} 不支持 comparator")

    try:
        save_to = normalize_save_to(step, field_path=field_path)
    except ValueError as exc:
        raise ui_import_error(str(exc)) from exc
    if save_to:
        normalized["saveTo"] = save_to
    return normalized


def ui_import_cases(payload: dict[str, Any]) -> list[Any]:
    # read_import_payload preserves mappings and wraps a root YAML list as {"items": [...]}.
    if isinstance(payload.get("items"), list) and len(payload) == 1:
        return payload["items"]
    if set(payload) & UI_IMPORT_CASE_FIELDS:
        return [payload]
    # Keep the two legacy wrappers accepted before the formal mapping/list contract.
    for key in ("cases", "uiCases"):
        if isinstance(payload.get(key), list) and len(payload) == 1:
            return payload[key]
    raise ui_import_error("最外层必须是单条用例对象或多条用例数组")


def validate_ui_import_payload(
    payload: dict[str, Any], *, library: bool = False
) -> list[dict[str, Any]]:
    cases = ui_import_cases(payload)
    if not cases:
        raise ui_import_error("用例不能为空")
    normalized_cases: list[dict[str, Any]] = []
    for case_index, case in enumerate(cases):
        field_path = f"cases[{case_index}]"
        if not isinstance(case, dict):
            raise ui_import_error(f"{field_path} 必须是对象")
        try:
            case = compile_case(case, complete=True)
        except ValueError as exc:
            raise ui_import_error(f"{field_path}: {exc}") from exc
        metadata = {}
        if library:
            metadata = {
                key: case.pop(key)
                for key in ("module", "requirementId", "softwareRepositoryId")
                if key in case
            }
        check_ui_import_fields(case, UI_IMPORT_CASE_FIELDS, field_path)
        name = require_non_empty_string(case.get("name"), f"{field_path}.name")
        if len(name) > 120:
            raise ui_import_error("用例名称不能超过120字符")
        enabled = require_boolean(case.get("enabled", True), f"{field_path}.enabled")
        order_no = require_positive_order(
            case.get("orderNo", case_index + 1), f"{field_path}.orderNo", case_index + 1
        )
        steps = case.get("stepsJson")
        if not isinstance(steps, list):
            raise ui_import_error(f"{field_path}.stepsJson 必须是数组")
        require_complete_ui_steps(steps, case_label=f"用例 {case_index + 1}")
        normalized_cases.append(
            {
                **metadata,
                "name": name,
                "enabled": enabled,
                "orderNo": order_no,
                "stepsJson": [
                    validate_ui_import_step(step, case_index, step_index)
                    for step_index, step in enumerate(steps)
                ],
            }
        )
    return normalized_cases


class UiTestCaseService:
    def __init__(
        self, repository: UiTestCaseRepository, *, deletion: ResourceDeletion | None = None
    ) -> None:
        self.deletion = deletion or SqlResourceDeletion()
        self.repository = repository

    async def get_accessible_entity(
        self, user_id: str, case_id: str, *, action: ProjectAction = "read"
    ) -> UiTestCase:
        case = await self.repository.get_case(case_id)
        if case is None:
            raise ErrNotFound()
        if action == "write":
            await lock_project_access(self.repository.session, user_id, case.project_id, action)
            case = await self.repository.get_case(case_id, lock=True)
            if case is None:
                raise ErrNotFound()
        else:
            await require_project_id(self.repository.session, user_id, case.project_id, action)
        return case

    async def _validate(
        self,
        user_id: str,
        project_id: str,
        name: str,
        requirement_id: str | None,
        software_repository_id: str | None,
    ) -> None:
        if not name or not name.strip():
            raise ErrBadRequest()
        if requirement_id:
            await require_requirement_in_project(
                self.repository, user_id, requirement_id, project_id
            )
        if software_repository_id and not await self.repository.validate_repository(
            project_id, software_repository_id
        ):
            raise ErrNotFound()

    async def _commit(self) -> None:
        try:
            await self.repository.commit()
        except IntegrityError as exc:
            await self.repository.rollback()
            detail = str(exc.orig)
            if (
                "uk_ui_case_project_name" in detail
                or "ui_test_cases.project_id, ui_test_cases.name" in detail
            ):
                raise dynamic_error(ErrBadRequest, "项目内 UI 用例名称重复") from exc
            raise

    async def create(self, user_id: str, project_id: str, body: UiCaseRequest) -> dict:
        await lock_project_access(self.repository.session, user_id, project_id, "write")
        case = UiTestCase(case_id=new_id(), project_id=project_id, **body.model_dump())
        await self._validate(
            user_id, project_id, body.name, body.requirement_id, body.software_repository_id
        )
        case.steps_json = await bind_ui_uploads(self.repository, project_id, body.steps_json)
        self.repository.add(case)
        await self._commit()
        return await self.get(user_id, case.case_id)

    async def import_cases(self, user_id: str, project_id: str, payload: Any, file: Any) -> dict:
        await require_project_id(self.repository.session, user_id, project_id, "write")
        await self.repository.session.rollback()
        parsed = await read_import_payload(payload, file)
        cases = validate_ui_import_payload(parsed, library=True)
        await lock_project_access(self.repository.session, user_id, project_id, "write")
        rows = []
        for item in cases:
            try:
                body = UiCaseRequest.model_validate(
                    {key: value for key, value in item.items() if key not in {"enabled", "orderNo"}}
                )
            except ValidationError as exc:
                raise ui_import_error("用例元数据不合法") from exc
            row = UiTestCase(case_id=new_id(), project_id=project_id, **body.model_dump())
            await self._validate(
                user_id, project_id, body.name, body.requirement_id, body.software_repository_id
            )
            rows.append(row)
        for row in rows:
            self.repository.add(row)
        await self._commit()
        return dict(
            imported=len(cases),
            imported_case_count=len(cases),
            imported_step_count=sum(len(item["stepsJson"]) for item in cases),
        )

    async def list(self, user_id: str, project_id: str, **filters: Any) -> dict:
        await require_project_id(self.repository.session, user_id, project_id)
        return await self.repository.page(project_id, **filters)

    async def summary(self, user_id: str, project_id: str) -> dict:
        await require_project_id(self.repository.session, user_id, project_id)
        return await self.repository.summary(project_id)

    async def batch_set_invalidated(
        self, user_id: str, project_id: str, case_ids: Sequence[str], invalidated: bool
    ) -> dict:
        return await batch_set_invalidated(
            self.repository,
            self.repository.session,
            user_id,
            project_id,
            case_ids,
            invalidated,
        )

    async def get(self, user_id: str, case_id: str) -> dict:
        await self.get_accessible_entity(user_id, case_id)
        return dump(UiCaseDetailResponse, (await self.repository.views([case_id], detail=True))[0])

    async def update(self, user_id: str, case_id: str, body: dict[str, Any]) -> dict:
        case = await self.get_accessible_entity(user_id, case_id, action="write")
        if isinstance(body.get("stepsJson"), list):
            body["stepsJson"] = await bind_ui_uploads(
                self.repository, case.project_id, body["stepsJson"]
            )
        await self._validate(
            user_id,
            case.project_id,
            body.get("name", case.name),
            body.get("requirementId"),
            body.get("softwareRepositoryId"),
        )
        nullable = frozenset({"requirement_id", "software_repository_id"})
        apply_patch(case, body, {"name", "steps_json", "module", *nullable}, nullable=nullable)
        await self._commit()
        return await self.get(user_id, case_id)

    async def change_link(
        self,
        user_id: str,
        case_id: str,
        link_id: str | None = None,
        body: UiLinkCreate | UiLinkPatch | None = None,
        *,
        review: bool = False,
    ) -> dict:
        case = await self.get_accessible_entity(user_id, case_id, action="write")
        links = await self.repository.links([case_id])
        link: UiCaseFunctionLink | None
        if isinstance(body, UiLinkCreate):
            if any(row.function_case_id == body.function_case_id for row in links):
                raise dynamic_error(ErrBadRequest, "功能用例已绑定")
            link = UiCaseFunctionLink(
                link_id=new_id(),
                project_id=case.project_id,
                ui_case_id=case_id,
                source="manual",
                **body.model_dump(),
            )
        else:
            link = next((row for row in links if row.link_id == link_id), None)
            if link is None:
                raise ErrNotFound()
            if body is not None:
                apply_patch(link, body.model_dump(exclude_unset=True), {"coverage", "limitations"})
                link.source = "manual"
            elif review:
                link.reviewed_at = datetime.now(UTC)
            else:
                await self.repository.session.delete(link)
                await self.repository.commit()
                return {}
        if review or isinstance(body, UiLinkCreate):
            fc = (await self.repository.functions(case.project_id, [link.function_case_id])).get(
                link.function_case_id
            )
            if fc is None:
                raise ErrNotFound()
            link.synced_function_hash = function_case_sync_hash(fc)
            self.repository.add(link)
        await self.repository.commit()
        views = await self.repository.link_views([case_id])
        return next(row for row in views[case_id] if row["link_id"] == link.link_id)

    async def delete(self, user_id: str, case_id: str) -> dict:
        case = await self.get_accessible_entity(user_id, case_id, action="write")
        await self.deletion.delete(self.repository.session, case)
        await self.repository.commit()
        return {}
