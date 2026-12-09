"""Result count fields shared by API collection and UI suite runs."""

from testing_agent.core.enums import RunStatus

ITEM_COUNT_FIELDS = {
    RunStatus.SUCCESS.value: "success_count",
    "passed": "success_count",
    RunStatus.FAILED.value: "failed_count",
    RunStatus.ERROR.value: "error_count",
    RunStatus.SKIPPED.value: "skipped_count",
}
