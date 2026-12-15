"""Execute a UI case on its own page or on the page shared by its suite."""

from datetime import datetime

from ..contracts.types import ScreenshotPolicy, UiStepDefinition, UiStepRunResult
from ..control_plane.client import ExecutionLeaseLost
from ..core import logger
from ..core.reporting import now_iso
from .browser_cancellation import await_browser_operation
from .step_executor import StepExecutionContext, StepExecutor
from .step_progress import report_steps
from .step_results import build_failed_step_result


async def execute_steps(
    executor: StepExecutor,
    context: StepExecutionContext,
    steps: list[UiStepDefinition],
    results: list[UiStepRunResult],
    screenshot_policy: ScreenshotPolicy,
    *,
    item_id: str | None = None,
) -> str | None:
    """Append completed steps as they finish. Only None means no failure occurred."""
    failure = None
    page = context.page
    client = context.file_client
    for index, step in enumerate(steps, 1):
        order = step.order_no or index
        started_iso = now_iso()
        started = datetime.now().timestamp()
        await report_steps(
            client, context.task_id, item_id, results, step, order, started_iso
        )
        try:
            result = await await_browser_operation(
                executor.execute(step, order, context), page
            )
            if screenshot_policy == "after_each_step":
                result.screenshot_path = await await_browser_operation(
                    executor.capture_step_screenshot(
                        page, context.artifact_dir, order, context.masked_locators
                    ),
                    page,
                )
        except ExecutionLeaseLost:
            raise
        except Exception as error:
            failure = str(error)
            result = build_failed_step_result(
                step,
                order,
                started_iso,
                started,
                failure,
                save_results=getattr(error, "save_results", None),
                used_variables=getattr(error, "used_variables", None),
            )
            if screenshot_policy in ("on_failure", "after_each_step"):
                try:
                    result.screenshot_path = await await_browser_operation(
                        executor.capture_failure_screenshot(
                            page, context.artifact_dir, order, context.masked_locators
                        ),
                        page,
                    )
                except ExecutionLeaseLost:
                    raise
                except Exception as capture_error:
                    logger.warn(
                        "capture failure screenshot error",
                        {
                            "taskId": context.task_id,
                            "itemId": item_id,
                            "stepOrderNo": order,
                            "errorType": type(capture_error).__name__,
                        },
                    )
        results.append(result)
        await report_steps(client, context.task_id, item_id, results)
        if not result.success and not step.continue_on_failure:
            break
    return failure
