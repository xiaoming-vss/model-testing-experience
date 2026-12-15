"""Regression examples distilled from the DFMR workflow and depth switch changes."""

import json
from types import SimpleNamespace

import pytest
from support.requirement_versions import material_artifact

from testing_agent.repositories.historical_requirement_materials import HistoricalMaterial
from testing_agent.services import historical_requirement_inputs as inputs


def sources(stage, content):
    source = SimpleNamespace(
        stage=stage, content=json.dumps(content), snapshot_id="snap", source_kind="current"
    )
    return SimpleNamespace(
        selected_content=[source], manifest=SimpleNamespace(selected_sources=[source])
    )


def section(title, *texts):
    return {
        "title": title,
        "items": [{"text": t, "status": "confirmed", "materialBlockIds": ["B1"]} for t in texts],
    }


@pytest.mark.asyncio
async def test_entry_survives_many_matching_rules_with_original_section_numbers(monkeypatch):
    material = material_artifact()
    current = material["functions"][0]
    current.update(
        name="深度开关",
        sections=[
            section("页面入口", "任务详情页的自动标注菜单"),
            section("功能使用与业务规则", "深度开关归入自动标注菜单，关闭后不生成深度信息"),
        ],
    )
    old = dict(
        current,
        sections=[
            section("功能目标与背景", "控制深度产物"),
            section("页面入口", "任务详情页顶部独立入口"),
            section(
                "功能使用与业务规则", *[f"深度开关关闭后不生成深度信息，设备{i}" for i in range(7)]
            ),
        ],
    )

    async def rows(*args, **kwargs):
        yield HistoricalMaterial("previous", "old", [old])

    async def empty(*args, **kwargs):
        return []

    monkeypatch.setattr(inputs, "iter_project_materials", rows)
    monkeypatch.setattr(inputs, "read_adopted_relation_results", empty)
    result = await inputs.build_historical_requirement_input(
        None, project_id="p", requirement_id="now", sources=sources("extracting_text", material)
    )
    assert result["currentRequirement"]["items"][0]["text"] == "任务详情页的自动标注菜单"
    items = result["historicalRequirements"][0]["items"]
    assert ("1-2-1", "任务详情页顶部独立入口") in [(i["itemId"], i["text"]) for i in items]
    assert len({i["itemId"] for i in items}) == len(items)
    assert any(i["sectionTitle"] == "功能使用与业务规则" for i in items)


@pytest.mark.asyncio
async def test_entry_cannot_displace_the_business_rule_or_pull_in_generic_matches(monkeypatch):
    material = material_artifact()
    current = material["functions"][0]
    current.update(
        name="切片调整", sections=[section("功能使用与业务规则", "切片完成后取消语义分析")]
    )
    old = dict(
        current,
        sections=[
            section("页面入口", *[f"切片完成后取消语义分析入口{i}" for i in range(6)]),
            section("完整业务流程", "切片完成后等待语义分析"),
        ],
    )

    async def rows(*args, **kwargs):
        yield HistoricalMaterial("previous", "old", [old])
        yield HistoricalMaterial(
            "unrelated",
            "other",
            [dict(current, name="付款", sections=[section("完整业务流程", "付款完成")])],
        )

    async def empty(*args, **kwargs):
        return []

    monkeypatch.setattr(inputs, "iter_project_materials", rows)
    monkeypatch.setattr(inputs, "read_adopted_relation_results", empty)
    result = await inputs.build_historical_requirement_input(
        None, project_id="p", requirement_id="now", sources=sources("extracting_text", material)
    )
    history = result["historicalRequirements"]
    assert [h["requirementId"] for h in history] == ["previous"]
    assert "1-2-1" in {item["itemId"] for item in history[0]["items"]}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("previous", "current", "expected"),
    [
        ("语义分析成功后进入语义切片", "切片完成后直接进入模型处理", {"retry", "upload", "cross"}),
        ("任务详情页的深度开关入口位置不变", "深度开关移入自动标注菜单", {"entry"}),
        ("保存", "提交", {"short"}),
        ("最多重试 3 次", "最多重试 5 次", {"retry"}),
        ("清洗后上传并切片", "清洗后切片再上传", {"weak"}),
    ],
)
async def test_verification_preserves_cross_module_evidence_and_skips_noise(
    monkeypatch, previous, current, expected
):
    from testing_agent.services.historical_test_case_inputs import (
        FunctionTestCaseRepository,
        build_historical_test_case_input,
    )

    examples = [
        ("noise", "清洗进度", "等待完成", "处理完成后进入列表"),
        ("retry", "语义分析失败后重试", "点击重试", "重新进入等待语义分析"),
        ("upload", "云端上传", "等待上传完成", "进入等待语义分析"),
        ("cross", "状态流转", "查询日志", "下个阶段是语义切片"),
        ("entry", "验证深度开关入口", "打开任务详情页", "开关位于顶部"),
        ("short", "表单", "保存", "操作成功"),
        ("digit", "分页", "打开第 3 页", "展示明细"),
        ("weak", "清洗、上传、切片", "检查进度", "操作成功"),
        ("summary", "调整流程", "导出日志", "可以下载"),
    ]

    async def cases(*args):
        return [
            (
                SimpleNamespace(
                    case_id=k,
                    suite_id="suite",
                    module="流程",
                    title=title,
                    content_json={
                        "preconditions": [],
                        "steps": [{"action": action, "expected": outcome}],
                    },
                ),
                "old",
            )
            for k, title, action, outcome in examples
        ]

    monkeypatch.setattr(
        FunctionTestCaseRepository, "list_active_for_historical_requirements", cases
    )
    impact = dict(
        impactId="change",
        reviewStatus="proposed",
        ruleEffect="changed",
        scope=dict(roles=[], states=[], conditions=[]),
        previousRule=previous,
        currentRule=current,
        changeSummary="调整流程",
        currentItemIds=["1-1-1"],
        historicalItemIds=["1-1-1"],
    )
    rel = dict(
        schemaVersion="0.1",
        artifactType="historical_requirement_relation_analysis",
        requirementId="now",
        materialSnapshotId="material",
        relations=[
            dict(
                relationId="r",
                historicalRequirementId="old",
                historicalMaterialSnapshotId="old-material",
                relationType="changes",
                impacts=[impact, dict(impact, impactId="overlap")],
            )
        ],
        openQuestions=[],
    )
    selected = sources("historical_requirement_relations", rel)
    item = dict(
        itemId="1-1-1",
        functionId="f",
        functionName="处理",
        sectionTitle="功能使用与业务规则",
        text=current,
        status="confirmed",
        materialBlockIds=["B1"],
    )
    selected.selected_content[0].frozen_material = json.dumps(
        dict(
            schemaVersion="0.1",
            artifactType="historical_requirement_relation_input",
            currentRequirement=dict(
                requirementId="now",
                materialSnapshotId="material",
                items=[
                    item,
                    dict(item, itemId="1-1-2", text="本期不关注旧数据"),
                    dict(item, itemId="1-1-3", status="unconfirmed", text="未确认"),
                ],
            ),
            historicalRequirements=[
                dict(
                    requirementId="old",
                    materialSnapshotId="old-material",
                    items=[dict(item, text=previous)],
                )
            ],
            knownRelations=[],
        )
    )
    result = await build_historical_test_case_input(
        None,
        project_id="p",
        requirement_id="now",
        sources=selected,
    )
    for b in result["batches"]:
        for candidate in b["candidateCases"]:
            if candidate["steps"]:
                assert candidate["contentScope"] == "full_case"
                assert candidate == result["fullCases"][candidate["caseId"]]
            else:
                assert candidate["contentScope"] == "matched_excerpt"
    assert set(result["fullCases"]) == expected
    assert {c["caseId"] for b in result["batches"] for c in b["candidateCases"]} == expected

    assert sum(len(b["candidateCases"]) for b in result["batches"]) == len(expected)
    assert result["reviewContext"] == {
        "caseImpacts": {key: ["change", "overlap"] for key in expected},
        "confirmedItems": {"1-1-1": current, "1-1-2": "本期不关注旧数据"},
    }
