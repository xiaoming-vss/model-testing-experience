from uuid import UUID

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from support.ai_execution import AsyncSessionAdapter  # noqa: F401
from support.ai_execution import db as db
from support.function_case_content import (
    prepare as prepare,
)

from testing_agent.domain.function_case_content import CaseContent, from_legacy
from testing_agent.models.function_test_case import FunctionTestCase
from testing_agent.repositories.function_test_case import FunctionTestCaseRepository
from testing_agent.schemas.function_test_case import FunctionCaseRequest
from testing_agent.services.function_case_import import FunctionCaseImporter
from testing_agent.services.function_test_case import FunctionTestCaseService


def test_numbered_pairs_and_unmatched_text_conversion():
    assert from_legacy("1. 条件甲\n2. 条件乙", "1. 打开\n2. 保存", "1. 显示\n2. 成功") == {
        "preconditions": ["条件甲", "条件乙"],
        "steps": [{"action": "打开", "expected": "显示"}, {"action": "保存", "expected": "成功"}],
    }
    steps, expected = "1. 打开\n2. 保存", "1. 最终成功"
    assert from_legacy("", steps, expected)["steps"] == [{"action": steps, "expected": expected}]
    assert (
        from_legacy("", "一段多行\n操作文字", "完整预期")["steps"][0]["action"]
        == "一段多行\n操作文字"
    )


@pytest.mark.parametrize(
    "content",
    [
        {"preconditions": "text", "steps": []},
        {"preconditions": [], "steps": [{"action": "x"}]},
        {"preconditions": [], "steps": [{"action": 1, "expected": "x"}]},
        {"preconditions": [], "steps": [], "unknown": True},
    ],
)
def test_content_contract_rejects_invalid_shapes(content):
    with pytest.raises(ValidationError):
        CaseContent.model_validate(content)


@pytest.mark.asyncio
async def test_structured_create_edit_and_legacy_update(db):
    prepare(db)
    service = FunctionTestCaseService(FunctionTestCaseRepository(AsyncSessionAdapter(db)))
    content = {
        "preconditions": ["先登录"],
        "steps": [{"action": "打开\n保持多行", "expected": "可见"}],
    }
    response = await service.create(
        "u1", "function-suite", FunctionCaseRequest(title="结构用例", content=content)
    )
    assert response["content"] == content
    assert response["steps"] == "打开\n保持多行"
    content["steps"].append({"action": "提交", "expected": "成功"})
    updated = await service.update("u1", response["caseId"], {"content": content})
    assert updated["content"]["steps"][1]["expected"] == "成功"
    legacy = await service.update(
        "u1",
        response["caseId"],
        {
            "steps": "1. 新操作",
            "expectedResults": "1. 新预期",
        },
    )
    assert legacy["content"]["steps"] == [{"action": "新操作", "expected": "新预期"}]
    db.expunge_all()
    stored = db.scalar(select(FunctionTestCase))
    assert stored.content_json == legacy["content"]
    assert not {"preconditions", "steps", "expected_results"} & set(
        FunctionTestCase.__table__.columns.keys()
    )


@pytest.mark.asyncio
async def test_manual_case_creation_stores_a_platform_generated_identifier(db):
    prepare(db)
    service = FunctionTestCaseService(FunctionTestCaseRepository(AsyncSessionAdapter(db)))
    created = [
        await service.create("u1", "function-suite", FunctionCaseRequest(title=title))
        for title in ("人工用例甲", "人工用例乙")
    ]

    identifiers = [case["caseId"] for case in created]
    for identifier in identifiers:
        assert UUID(identifier).version == 4
    assert len(set(identifiers)) == 2

    db.expunge_all()
    stored = {case.title: case.case_id for case in db.scalars(select(FunctionTestCase))}
    assert stored == {"人工用例甲": identifiers[0], "人工用例乙": identifiers[1]}

    edited = await service.update("u1", identifiers[0], {"title": "人工用例甲（改）"})
    assert edited["caseId"] == identifiers[0]


@pytest.mark.asyncio
async def test_import_rejects_invalid_structured_body(db):
    from testing_agent.core.errors import AppError

    prepare(db)
    service = FunctionCaseImporter(FunctionTestCaseRepository(AsyncSessionAdapter(db)))
    with pytest.raises(AppError, match="正文格式不正确"):
        await service.import_cases(
            "u1",
            "function-suite",
            {
                "cases": [
                    {
                        "title": "无效",
                        "content": {"preconditions": "非数组", "steps": []},
                    }
                ]
            },
            None,
        )
    assert db.scalar(select(FunctionTestCase)) is None


@pytest.mark.asyncio
async def test_zentao_export_preserves_multiline_step_boundaries():
    from testing_agent.services.function_case_push_flow import export_payload

    case = FunctionTestCase(
        case_id="multi",
        suite_id="suite",
        title="多行",
        content={
            "preconditions": ["已登录"],
            "steps": [
                {"action": "输入账号\n输入密码", "expected": "保持页面\n展示输入"},
                {"action": "提交", "expected": "成功"},
            ],
        },
    )
    payload = export_payload(case, {"module": 0, "story": 4})
    assert payload["steps"] == ["输入账号\n输入密码", "提交"]
    assert payload["expects"] == ["保持页面\n展示输入", "成功"]


async def test_legacy_partial_edit_keeps_untouched_structured_sections(db):
    prepare(db)
    service = FunctionTestCaseService(FunctionTestCaseRepository(AsyncSessionAdapter(db)))
    content = {
        "preconditions": ["1. 原始编号\n2. 同一段"],
        "steps": [{"action": "1. 打开\n2. 保持", "expected": "1. 可见\n2. 成功"}],
    }
    created = await service.create(
        "u1", "function-suite", FunctionCaseRequest(title="部分编辑", content=content)
    )
    case_id = created["caseId"]
    edited = await service.update("u1", case_id, {"steps": "修改", "expectedResults": "成功"})
    assert edited["content"]["preconditions"] == content["preconditions"]
    await service.update("u1", case_id, {"content": content})
    edited = await service.update("u1", case_id, {"preconditions": ""})
    assert edited["content"] == {"preconditions": [], "steps": content["steps"]}


def test_oversized_numbering_is_preserved_as_plain_text():
    text = "9" * 5000 + ". 原文"
    assert from_legacy(text)["preconditions"] == [text]
