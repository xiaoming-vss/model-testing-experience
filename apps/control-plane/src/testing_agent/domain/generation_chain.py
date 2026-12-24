"""Requirement generation chain vocabulary and stage dependency rules.

Stage definitions are shared by legacy chains and candidate chains. Candidate
chains use one adopted current result per stage, with explicit trial sources.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

HISTORICAL_REQUIREMENT_STAGE = "historical_requirement_relations"
HISTORICAL_TEST_STAGE = "historical_test_case_verification"
HISTORICAL_STAGES = {HISTORICAL_REQUIREMENT_STAGE, HISTORICAL_TEST_STAGE}
CANDIDATE_DELETED_REASON = "审核未通过，候选产物已删除"
API_INTERFACE_CONFIG = "interface_config"

CHAIN_LABELS = {
    "requirement_analysis": "需求分析",
    "function": "功能测试",
    "api": "API 测试",
    "ui": "UI 测试",
    "perf": "性能测试",
}


@dataclass(frozen=True, slots=True)
class StageDefinition:
    label: str
    field: str
    required: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()
    continuation: str | None = None
    final: bool = False
    json_artifact: bool = True


# Order controls display only. A terminal worker submission can still be adopted
# and followed by a separate attempt, including historical verification.
STAGE_DEFINITIONS = {
    "requirement_analysis": {
        "requirement_review": StageDefinition(
            "需求评审", "reviewOutput", continuation="extracting_text"
        ),
        "extracting_text": StageDefinition(
            "材料整理", "firstStepOutput", continuation=HISTORICAL_REQUIREMENT_STAGE, final=True
        ),
        HISTORICAL_REQUIREMENT_STAGE: StageDefinition(
            "历史需求关联",
            "historicalRequirementRelations",
            ("extracting_text",),
            continuation=HISTORICAL_TEST_STAGE,
            final=True,
        ),
        HISTORICAL_TEST_STAGE: StageDefinition(
            "历史用例核验",
            "historicalTestCaseVerification",
            (HISTORICAL_REQUIREMENT_STAGE,),
            final=True,
        ),
    },
    "function": {
        "requirement_analysis": StageDefinition(
            "测试范围风险分析",
            "requirementAnalysis",
            ("extracting_text",),
            continuation="case_names",
        ),
        "case_names": StageDefinition(
            "测试点", "caseNames", ("requirement_analysis",), continuation="detailed_cases"
        ),
        "detailed_cases": StageDefinition(
            "完整用例",
            "resultYaml",
            ("requirement_analysis", "case_names"),
            (HISTORICAL_TEST_STAGE,),
            final=True,
            json_artifact=False,
        ),
    },
    "api": {
        API_INTERFACE_CONFIG: StageDefinition(
            "接口配置", "apiInterfaceConfig", continuation="interface_extract"
        ),
        "interface_extract": StageDefinition(
            "接口配置提取",
            "apiExtraction",
            optional=(API_INTERFACE_CONFIG,),
            continuation="api_design",
        ),
        "api_design": StageDefinition(
            "接口用例设计", "apiDesign", ("interface_extract",), continuation="generate"
        ),
        "generate": StageDefinition(
            "API 用例生成",
            "resultYaml",
            ("interface_extract", "api_design"),
            final=True,
            json_artifact=False,
        ),
    },
    "perf": {
        "perf_scenarios": StageDefinition(
            "性能场景分析",
            "perfScenarios",
            ("extracting_text", API_INTERFACE_CONFIG),
            ("detailed_cases",),
            continuation="perf_plans",
        ),
        "perf_plans": StageDefinition(
            "压测方案设计", "perfPlans", ("perf_scenarios",), continuation="perf_cases"
        ),
        "perf_cases": StageDefinition(
            "性能用例生成", "resultYaml", ("perf_plans",), ("generate",), final=True
        ),
    },
    "ui": {
        "ui_surface": StageDefinition("UI 元素盘点", "uiSurface", continuation="ui_design"),
        "ui_design": StageDefinition(
            "UI 用例设计", "uiDesign", ("ui_surface",), continuation="ui_yaml"
        ),
        "ui_yaml": StageDefinition(
            "用例 YAML", "resultYaml", ("ui_surface", "ui_design"), final=True, json_artifact=False
        ),
    },
}

CHAIN_KINDS = tuple(CHAIN_LABELS)

# Auxiliary tasks have independent slots and may reuse a chain's stage name.
_AUXILIARY = {
    "repository_profile": {"generate": "仓库画像"},
    "api_interface_match": {"match": "接口匹配"},
}
_STAGES = {name: rule for stages in STAGE_DEFINITIONS.values() for name, rule in stages.items()}
STAGE_CONFIG_FIELDS = {name: rule.field for name, rule in _STAGES.items()}


def stage_names(kind: str) -> tuple[str, ...]:
    return tuple(STAGE_DEFINITIONS[kind]) if kind in STAGE_DEFINITIONS else tuple(_AUXILIARY[kind])


def initial_stage_names(kind: str) -> tuple[str, ...]:
    return tuple(stage for stage in stage_names(kind) if stage != API_INTERFACE_CONFIG)


def stage_label(kind: str, stage: str) -> str:
    if stage in _AUXILIARY.get(kind, {}):
        return _AUXILIARY[kind][stage]
    return _STAGES[stage].label if stage in _STAGES else stage


def kind_for_stage(stage: str) -> str:
    return next((kind for kind, stages in STAGE_DEFINITIONS.items() if stage in stages), "")


def continuation_stage(kind: str, stage: str) -> str | None:
    rule = STAGE_DEFINITIONS.get(kind, {}).get(stage)
    return rule.continuation if rule else None


def is_final_stage(kind: str, stage: str) -> bool:
    rule = STAGE_DEFINITIONS.get(kind, {}).get(stage)
    return rule.final if rule else stage in _AUXILIARY.get(kind, {})


def upstream_stages(
    kind: str, stage: str, *, root_kinds: frozenset[str] = frozenset()
) -> tuple[str, ...]:
    """Only a server-frozen recording root can replace the UI design and surface."""
    if (kind, stage) == ("ui", "ui_yaml") and root_kinds == {"ui_recorded_cases"}:
        return ()
    rule = STAGE_DEFINITIONS.get(kind, {}).get(stage)
    return rule.required if rule else ()


def optional_upstream_stages(kind: str, stage: str) -> tuple[str, ...]:
    rule = STAGE_DEFINITIONS.get(kind, {}).get(stage)
    return rule.optional if rule else ()


def artifact_is_json(stage: str, artifact_format: str | None = None) -> bool:
    if artifact_format:
        return artifact_format == "json"
    return stage in _STAGES and _STAGES[stage].json_artifact


def artifact_value(stage: str, content: str, artifact_format: str | None = None) -> Any:
    if artifact_is_json(stage, artifact_format):
        try:
            return json.loads(content)
        except (TypeError, ValueError):
            return content
    return content
