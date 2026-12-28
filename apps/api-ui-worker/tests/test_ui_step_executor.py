from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from test_worker.contracts.types import UiStepDefinition
from test_worker.control_plane.client import (
    ControlPlaneRequestError,
    ExecutionLeaseLost,
)
from test_worker.ui.step_executor import (
    StepExecutionContext,
    StepExecutionFailure,
    StepExecutor,
    _take_named_screenshot,
)


def test_assert_text_uses_operation_value_and_ignores_expect_value(monkeypatch) -> None:
    class FakeLocator:
        async def text_content(self) -> str:
            return "操作成功"

    monkeypatch.setattr(
        "test_worker.ui.step_executor.resolve_locator",
        lambda page, step: FakeLocator(),
    )

    step = UiStepDefinition(
        keyword="assert_text",
        locator_value="#result",
        operation_value="操作成功",
        expect_value="不应读取此字段",
        comparator="eq",
    )
    context = StepExecutionContext(
        page=object(),
        artifact_dir="",
        default_step_timeout_ms=5000,
    )

    result = asyncio.run(StepExecutor().execute(step, 1, context))

    assert result.success is True
    assert result.actual_value == "操作成功"


@pytest.mark.parametrize(
    ("keyword", "locator_value", "expected_state"),
    [
        ("assert_visible", "#submit", "visible"),
        ("assert_hidden", "text=转换格式必填", "hidden"),
    ],
)
def test_assert_visibility_uses_operation_value_as_timeout(
    monkeypatch, keyword: str, locator_value: str, expected_state: str
) -> None:
    captured: dict[str, object] = {}

    class FakeLocator:
        async def wait_for(self, *, state: str, timeout: int) -> None:
            captured["state"] = state
            captured["timeout"] = timeout

    monkeypatch.setattr(
        "test_worker.ui.step_executor.resolve_locator",
        lambda page, step: FakeLocator(),
    )

    step = UiStepDefinition(
        keyword=keyword,
        locator_value=locator_value,
        operation_value="2500",
        timeout_ms=9000,
    )
    context = StepExecutionContext(
        page=object(),
        artifact_dir="",
        default_step_timeout_ms=5000,
    )

    result = asyncio.run(StepExecutor().execute(step, 1, context))

    assert result.success is True
    assert captured == {"state": expected_state, "timeout": 2500}


def test_assert_url_uses_operation_value_and_ignores_expect_value() -> None:
    class FakePage:
        url = "https://example.test/dashboard"

    step = UiStepDefinition(
        keyword="assert_url",
        operation_value="https://example.test/dashboard",
        expect_value="https://wrong.example.test",
        comparator="eq",
    )
    context = StepExecutionContext(
        page=FakePage(),
        artifact_dir="",
        default_step_timeout_ms=5000,
    )

    result = asyncio.run(StepExecutor().execute(step, 1, context))

    assert result.success is True
    assert result.actual_value == "https://example.test/dashboard"


@pytest.mark.parametrize("keyword", ["assert_text", "assert_url"])
def test_assertion_rejects_missing_operation_value(keyword, monkeypatch) -> None:
    class FakeLocator:
        async def text_content(self) -> str:
            return "anything"

    class FakePage:
        url = "https://example.test/dashboard"

    monkeypatch.setattr(
        "test_worker.ui.step_executor.resolve_locator",
        lambda page, step: FakeLocator(),
    )
    step = UiStepDefinition(keyword=keyword, locator_value="#result")
    context = StepExecutionContext(
        page=FakePage(),
        artifact_dir="",
        default_step_timeout_ms=5000,
    )

    with pytest.raises(Exception, match=f"{keyword} 缺少 operation_value"):
        asyncio.run(StepExecutor().execute(step, 1, context))


@pytest.mark.parametrize(
    ("keyword", "locator_value"),
    [
        ("assert_visible", "#submit"),
        ("assert_hidden", "text=转换格式必填"),
    ],
)
@pytest.mark.parametrize("operation_value", ["0", "-1"])
def test_assert_visibility_rejects_non_positive_timeout(
    keyword: str, locator_value: str, operation_value: str
) -> None:
    step = UiStepDefinition(
        keyword=keyword,
        locator_value=locator_value,
        operation_value=operation_value,
    )
    context = StepExecutionContext(
        page=object(),
        artifact_dir="",
        default_step_timeout_ms=5000,
    )

    with pytest.raises(Exception, match="必须为正整数"):
        asyncio.run(StepExecutor().execute(step, 1, context))


@pytest.mark.parametrize(
    ("filename", "expected"),
    [("登录页", "登录页.png"), ("shot.jpg", "shot.png"), ("step-1.png", "step-1.png")],
)
def test_screenshot_names_are_normalized_to_png(tmp_path, filename, expected) -> None:
    captured: dict[str, object] = {}

    class FakePage:
        async def screenshot(self, *, path: str, full_page: bool) -> None:
            captured["path"] = path
            Path(path).write_bytes(b"png")

    result = asyncio.run(_take_named_screenshot(FakePage(), str(tmp_path), filename))

    assert Path(result).name == expected
    assert Path(captured["path"]).name == expected


@pytest.mark.parametrize(
    "status, expected", [(404, StepExecutionFailure), (409, ExecutionLeaseLost)]
)
def test_upload_step_separates_a_missing_file_from_a_lost_lease(
    status, expected
) -> None:
    class Client:
        def download_ui_file(self, task_id, file_id, max_bytes):
            raise ControlPlaneRequestError(
                "GET", f"/tasks/{task_id}/files/{file_id}", status
            )

    class Page:
        url = "https://app.example.test/"

    step = UiStepDefinition(
        keyword="upload_file",
        locator_value="#file",
        order_no=1,
        test_data_file={
            "fileId": "file-1",
            "filename": "payload.bin",
            "contentType": "application/octet-stream",
            "size": 4,
            "sha256": "0" * 64,
        },
    )
    context = StepExecutionContext(
        page=Page(),
        artifact_dir="",
        default_step_timeout_ms=5000,
        file_client=Client(),
        task_id="task-1",
    )

    with pytest.raises(expected):
        asyncio.run(StepExecutor().execute(step, 1, context))


def test_resolve_role_locator_supports_json_exact_and_legacy_syntax() -> None:
    from test_worker.ui.locator import resolve_locator

    calls: list[tuple[str, str | None, bool | None]] = []

    class FakePage:
        def get_by_role(
            self, role: str, *, name: str | None = None, exact: bool | None = None
        ):
            calls.append((role, name, exact))
            return (role, name, exact)

    page = FakePage()
    assert resolve_locator(
        page,
        UiStepDefinition(
            keyword="click",
            locator_type="role",
            locator_value='{"role":"menuitem","name":"视频采集","exact":true}',
        ),
    ) == ("menuitem", "视频采集", True)
    assert resolve_locator(
        page,
        UiStepDefinition(
            keyword="click",
            locator_type="role",
            locator_value='{"role":"menuitem","name":"视频采集"}',
        ),
    ) == ("menuitem", "视频采集", False)
    assert resolve_locator(
        page,
        UiStepDefinition(
            keyword="click",
            locator_type="role",
            locator_value="menuitem::视频采集",
        ),
    ) == ("menuitem", "视频采集", None)

    with pytest.raises(ValueError, match="exact"):
        resolve_locator(
            page,
            UiStepDefinition(
                keyword="click",
                locator_type="role",
                locator_value='{"role":"menuitem","name":"视频采集","exact":"true"}',
            ),
        )
