"""Validate one editable generation-chain artifact before saving or approving it."""

import json
from types import SimpleNamespace
from typing import Any

from testing_agent.core.errors import ErrBadRequest, dynamic_error
from testing_agent.domain.acceptance_evidence import validate_evidence
from testing_agent.domain.functional_coverage import (
    validate_case_references,
    validate_coverage_links,
    validate_joint_checks,
    validate_pending,
)
from testing_agent.domain.generation_chain import (
    HISTORICAL_REQUIREMENT_STAGE,
    HISTORICAL_TEST_STAGE,
)
from testing_agent.domain.historical_requirement_artifacts import validate_historical_output
from testing_agent.domain.historical_test_case_artifacts import (
    validate_drafts,
    validate_verification_run_input,
    validate_verification_run_output,
)
from testing_agent.domain.test_scope_analysis import validate_test_scope
from testing_agent.domain.traceable_test_points import validate_traceable_test_points
from testing_agent.schemas.requirement_design import DesignKind
from testing_agent.services.ai_task_output import (
    generated_function_cases,
    generated_payload,
    validate_function_candidate_cases,
)
from testing_agent.services.api_import_payload import validate_api_collection_import_payload
from testing_agent.services.api_interface_match_outputs import validate_confirmed_extraction
from testing_agent.services.import_payload import parse_import_payload
from testing_agent.services.requirement_analysis_contracts import artifact
from testing_agent.services.ui_generation_contracts import validate_ui_output


def _json_object(value: object) -> dict | None:
    """Parse a frozen artifact, treating non-JSON text as unavailable upstream input."""
    if isinstance(value, dict):
        return value
    if not isinstance(value, str):
        return None
    try:
        parsed = json.loads(value)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def strict_json_object(content: str) -> dict[str, Any]:
    """复平面只做浅层严格解析：拒绝重复键、NaN 与 Infinity。"""

    def unique_pairs(pairs: list[tuple[Any, Any]]) -> dict:
        result: dict[Any, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"重复字段: {key}")
            result[key] = value
        return result

    def invalid_constant(value: str) -> None:
        raise ValueError(f"非法 JSON 数值: {value}")

    try:
        value = json.loads(content, object_pairs_hook=unique_pairs, parse_constant=invalid_constant)
    except ValueError as exc:
        raise dynamic_error(ErrBadRequest, "阶段产物必须是合法 JSON") from exc
    if not isinstance(value, dict) or not value:
        raise dynamic_error(ErrBadRequest, "阶段产物必须是非空 JSON 对象")
    return value


def _validate_api_design_shallow(value: dict[str, Any], extraction: Any) -> None:
    """控制面只校验设计产物的结构和接口归属；覆盖规则由 Worker 完整校验。"""

    if value.get("schemaVersion") != "api_test_design/1.0":
        raise dynamic_error(ErrBadRequest, "设计产物 schemaVersion 必须是 api_test_design/1.0")
    interfaces = value.get("interfaces")
    if not isinstance(interfaces, dict) or not interfaces:
        raise dynamic_error(ErrBadRequest, "设计产物必须包含非空 interfaces 对象")
    seen_ids: set[str] = set()
    seen_titles: set[str] = set()
    for name, item in interfaces.items():
        if not isinstance(name, str) or not name or not isinstance(item, dict):
            raise dynamic_error(ErrBadRequest, "设计产物接口项必须是对象")
        method, path = item.get("method"), item.get("path")
        cases = item.get("cases")
        if not isinstance(method, str) or not method or not isinstance(path, str) or not path:
            raise dynamic_error(ErrBadRequest, f"设计产物接口 {name} 缺少 method/path")
        if not isinstance(cases, list) or not cases:
            raise dynamic_error(ErrBadRequest, f"设计产物接口 {name} 的 cases 不能为空")
        for case in cases:
            if not isinstance(case, dict):
                raise dynamic_error(ErrBadRequest, f"设计产物接口 {name} 的用例必须是对象")
            case_id, title = case.get("id"), case.get("title")
            if (
                not isinstance(case_id, str)
                or not case_id
                or not isinstance(title, str)
                or not title
            ):
                raise dynamic_error(ErrBadRequest, f"设计产物接口 {name} 的用例缺少 id/title")
            if case_id in seen_ids or title.casefold() in seen_titles:
                raise dynamic_error(ErrBadRequest, "设计产物用例 id/title 必须全局唯一")
            seen_ids.add(case_id)
            seen_titles.add(title.casefold())
            if not isinstance(case.get("basis"), dict) or not isinstance(
                case.get("expected"), dict
            ):
                raise dynamic_error(ErrBadRequest, "设计产物用例必须包含 basis 和 expected")
            expected = case["expected"]
            if expected.get("statusClass") not in {"2xx", "4xx"}:
                raise dynamic_error(ErrBadRequest, "设计产物 statusClass 必须是 2xx 或 4xx")
    if isinstance(extraction, dict):
        if set(interfaces) != set(extraction):
            raise dynamic_error(ErrBadRequest, "设计产物接口集合必须与提取产物完全一致")
        for name, item in interfaces.items():
            baseline = extraction[name]
            if not isinstance(baseline, dict) or (
                item.get("method") != baseline.get("method")
                or item.get("path") != baseline.get("path")
            ):
                raise dynamic_error(
                    ErrBadRequest, f"设计产物接口 {name} 的 method/path 与提取产物不一致"
                )


def _frozen_inputs(source_snapshot: dict) -> tuple[dict, dict]:
    """Accept either a full input snapshot or its already-unwrapped source dict."""
    if not isinstance(source_snapshot, dict):
        return {}, {}
    source = source_snapshot.get("source")
    if isinstance(source, dict):
        config = source_snapshot.get("config")
        return source, config if isinstance(config, dict) else {}
    return source_snapshot, {}


def validate_detailed_history(
    content: str, history: dict, *, editing: bool, previous: dict | None = None
) -> list[dict[str, Any]]:
    result = strict_json_object(content)
    if not isinstance(result.get("cases"), list) or not isinstance(
        result.get("historicalCaseFindings"), list
    ):
        raise ErrBadRequest()
    # Older complete cases can reference a 0.3 verification without carrying its drafts.
    # Only the old snapshot shape may contain an entirely read-only set of findings.
    read_only_history = "currentCases" not in history and all(
        isinstance(row, dict) and "original" not in row and "draft" not in row
        for row in result["historicalCaseFindings"]
    )
    library = {c["caseId"]: c for c in history.get("currentCases", [])}
    verified = (
        validate_verification_run_output(history["verification"], history["input"])
        if "verification" in history
        else {"batches": []}
    )
    frozen = (
        validate_verification_run_input(history["input"])
        if "verification" in history
        else {"fullCases": {}, "batches": []}
    )
    originals = frozen["fullCases"]
    rules = {batch["batchId"]: batch["impact"] for batch in frozen["batches"]}
    drafts = {d["caseId"]: d for d in verified.get("drafts", [])}
    # A revision retains the human-edited draft from its frozen parent candidate.
    prior = {
        f["caseId"]: f["draft"]
        for f in (previous or {}).get("historicalCaseFindings", [])
        if "draft" in f
    }
    expected: dict[tuple[str, str, str], dict[str, Any]] = {}
    for batch in verified["batches"]:
        effective: dict[str, dict[str, Any]] = {}
        for round_result in (batch["firstPass"], batch["fullCasePass"]):
            if round_result:
                effective.update((item["caseId"], item) for item in round_result["caseFindings"])
        first = batch["firstPass"]
        for case_id, finding in effective.items():
            if finding["decision"] in {"reuse", "modify", "invalidate"}:
                expected[(first["batchId"], first["impactId"], case_id)] = finding
    for item in result["historicalCaseFindings"]:
        if not isinstance(item, dict) or not isinstance(item.get("pointRefs"), list):
            raise ErrBadRequest()
        if item.get("origin") == "current":
            key = item.get("caseId")
            saved = library.pop(key, None) if isinstance(key, str) else None
            if (
                not saved
                or item.get("original") != saved
                or item.get("caseSnapshotId") != saved["caseSnapshotId"]
                or item.get("decision") != "reuse"
                or "draft" in item
                or not item["pointRefs"]
                or "retentionReview" in item
                or key in originals
            ):
                raise dynamic_error(ErrBadRequest, "当前需求的正式用例仅允许按冻结原文复用")
            continue
        batch_id = item.get("batchId")
        impact_id = item.get("impactId")
        case_key = item.get("caseId")
        if (
            not isinstance(batch_id, str)
            or not isinstance(impact_id, str)
            or not isinstance(case_key, str)
        ):
            raise ErrBadRequest()
        if "rule" in item and item["rule"] != rules.get(batch_id):
            raise dynamic_error(ErrBadRequest, "历史规则与核验快照不一致")
        if "drafts" in verified and not read_only_history:
            if item.get("original") != originals.get(case_key):
                raise dynamic_error(ErrBadRequest, "历史用例原文与核验快照不一致")
            if case_key in drafts:
                if not editing and item.get("draft") != prior.get(case_key, drafts[case_key]):
                    raise dynamic_error(ErrBadRequest, "完整用例未使用已采用的修改草稿")
                try:
                    validate_drafts([item.get("draft")], {case_key: originals[case_key]})
                except ValueError as exc:
                    raise dynamic_error(ErrBadRequest, "修改草稿内容不完整或编号不匹配") from exc
            elif "draft" in item:
                raise ErrBadRequest()
        elif "original" in item or "draft" in item:
            raise ErrBadRequest()
        origin = expected.pop((batch_id, impact_id, case_key), None)
        if (
            origin
            and origin["decision"] == "invalidate"
            and "currentCases" in history
            and "drafts" in verified
        ):
            verdict = item.get("retentionReview")
            if (
                not isinstance(verdict, dict)
                or type(verdict.get("hold")) is not bool
                or not isinstance(verdict.get("reason"), str)
                or not verdict["reason"].strip()
            ):
                raise dynamic_error(ErrBadRequest, "失效建议缺少迁移复核")
            evidence = verdict.get("evidence")
            if (
                not isinstance(evidence, list)
                or any(
                    not isinstance(k, str) or k not in frozen["reviewContext"]["confirmedItems"]
                    for k in evidence
                )
                or (not verdict["hold"] and not evidence)
                or item["pointRefs"]
            ):
                raise dynamic_error(ErrBadRequest, "失效依据无效或错误抵扣了覆盖")
            if verdict["hold"]:
                origin = {**origin, "decision": "needs_confirmation"}
        elif "retentionReview" in item:
            raise ErrBadRequest()
        if origin is None or any(item.get(field) != value for field, value in origin.items()):
            raise dynamic_error(ErrBadRequest, "历史用例结论与冻结的核验结果不一致")
    if expected:
        raise dynamic_error(ErrBadRequest, "完整用例产物缺少冻结的历史用例结论")
    return result["historicalCaseFindings"]


async def validate_generation_artifact(
    kind: DesignKind,
    stage: str,
    content: str,
    source_snapshot: dict,
    *,
    editing: bool = False,
    previous: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """Return validated content and format without consulting mutable current inputs."""
    if not content.strip():
        raise dynamic_error(ErrBadRequest, "阶段产物不能为空")
    if kind == "perf":
        from testing_agent.domain.perf_generation import validate_output

        _, config = _frozen_inputs(source_snapshot)
        value = strict_json_object(content)
        validate_output(stage, config.get("perfInput") or {}, value, editing=editing)
        return json.dumps(value, ensure_ascii=False), "json"
    if (kind, stage) == ("requirement_analysis", HISTORICAL_TEST_STAGE):
        source, _ = _frozen_inputs(source_snapshot)
        try:
            value = validate_verification_run_output(content, source.get("sourceContent"))
        except ValueError as exc:
            raise dynamic_error(ErrBadRequest, "历史用例核验结果与冻结的规则或用例不一致") from exc
        return json.dumps(value, ensure_ascii=False), "json"
    if (kind, stage) == ("requirement_analysis", HISTORICAL_REQUIREMENT_STAGE):
        source, _ = _frozen_inputs(source_snapshot)
        try:
            value = validate_historical_output(content, source.get("sourceContent"))
        except ValueError as exc:
            raise dynamic_error(ErrBadRequest, "历史需求关联结果与本次冻结材料不一致") from exc
        return json.dumps(value, ensure_ascii=False), "json"
    if kind == "requirement_analysis":
        artifact_kind = {
            "requirement_review": "requirement_review",
            "extracting_text": "document_extraction",
        }.get(stage)
        if artifact_kind is None:
            raise ErrBadRequest()
        value = artifact(content, artifact_kind)
        return json.dumps(value, ensure_ascii=False), "json"
    if kind == "ui":
        source, _ = _frozen_inputs(source_snapshot)
        run = SimpleNamespace(snapshot_json=source)
        value = validate_ui_output(run, stage, content)
        if stage == "ui_yaml":
            return str(value), "yaml"
        return json.dumps(value, ensure_ascii=False), "json"
    if (kind, stage) == ("api", "api_design"):
        value = strict_json_object(content)
        source, config = _frozen_inputs(source_snapshot)
        extraction = config.get("apiExtraction")
        if extraction is None:
            extraction = source.get("apiExtraction")
        _validate_api_design_shallow(value, extraction)
        return json.dumps(value, ensure_ascii=False), "json"
    if (kind, stage) in {
        ("function", "requirement_analysis"),
        ("function", "case_names"),
        ("api", "interface_extract"),
    }:
        try:
            value = json.loads(content)
        except ValueError as exc:
            raise dynamic_error(ErrBadRequest, "阶段产物必须是合法 JSON") from exc
        if not isinstance(value, dict) or not value:
            raise dynamic_error(ErrBadRequest, "阶段产物必须是非空 JSON 对象")
        source, config = _frozen_inputs(source_snapshot)
        if kind == "api" and source.get("apiMatchContext") is not None:
            validate_confirmed_extraction(strict_json_object(content), source)
        if kind == "function" and stage == "requirement_analysis":
            raw_material = source.get("sourceContent")
            try:
                material = _json_object(raw_material)
                validate_test_scope(value, material)
            except (ValueError, TypeError, KeyError) as exc:
                raise dynamic_error(ErrBadRequest, str(exc)) from exc
        if kind == "function" and stage == "case_names":
            raw_material = source.get("sourceContent")
            raw_analysis = config.get("requirementAnalysis")
            try:
                material = _json_object(raw_material)
                analysis = _json_object(raw_analysis)
                if material is None or analysis is None:
                    raise ValueError("测试点缺少冻结的材料或测试范围分析")
                validate_traceable_test_points(value, material, analysis)
            except (ValueError, TypeError, KeyError) as exc:
                raise dynamic_error(ErrBadRequest, str(exc)) from exc
        return json.dumps(value, ensure_ascii=False), "json"
    if kind == "function" and stage == "detailed_cases":
        cases = generated_function_cases(content)
        source, config = _frozen_inputs(source_snapshot)
        upstream = _json_object(config.get("caseNames", source.get("caseNames"))) or {}
        points = upstream.get("testPoints")
        result = (
            strict_json_object(content)
            if points or content.lstrip().startswith("{")
            else generated_payload(content)
        )
        try:
            validate_case_references(result, cases, upstream)
        except (KeyError, TypeError, AttributeError, ValueError) as exc:
            raise dynamic_error(
                ErrBadRequest, "审核意见或用例来源引用无效，请核对用例和测试点编号"
            ) from exc
        try:
            if result.get("jointChecks") and "currentCases" not in (
                config.get("historyCasePlanning") or {}
            ):
                raise ValueError("未冻结正式用例")
            validate_joint_checks(result)
            validate_pending(result, _json_object(source.get("sourceContent")) or {}, upstream)
        except (TypeError, ValueError, AttributeError, KeyError) as exc:
            raise dynamic_error(ErrBadRequest, "联合覆盖或待确认项与冻结来源不一致") from exc
        if points or "assertionEvidence" in result:
            try:
                validate_evidence(result, points or [], editing=editing, previous=previous)
            except (ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
                raise dynamic_error(
                    ErrBadRequest, "断言与用例步骤不匹配，请检查来源和步骤序号"
                ) from exc
            if editing:
                content = json.dumps(result, ensure_ascii=False)
        history = config.get("historyCasePlanning")
        if isinstance(history, dict):
            validate_detailed_history(
                content, history, editing=editing, previous=_json_object(config.get("resultYaml"))
            )
            if "currentCases" in history:
                try:
                    validate_coverage_links(
                        strict_json_object(content),
                        _json_object(history.get("verification")) or {},
                        _json_object(source.get("sourceContent")) or {},
                        upstream,
                    )
                except (ValueError, KeyError, TypeError, AttributeError) as exc:
                    raise dynamic_error(
                        ErrBadRequest, "覆盖复核与冻结的测试点、原文或用例不一致"
                    ) from exc
        elif result.get("historicalCaseFindings") or (
            not cases
            and not (
                (editing or config.get("resultYaml"))
                and points
                and all(row["status"] == "excluded" for row in result["assertionEvidence"])
            )
        ):
            raise ErrBadRequest()
        validate_function_candidate_cases(cases)
        return content, "yaml"
    if kind == "api" and stage == "generate":
        payload = parse_import_payload(content)
        await validate_api_collection_import_payload(payload)
        return content, "yaml"
    raise ErrBadRequest()
