"""Format Worker task route templates with a single encoded path segment."""

from string import Formatter
from urllib.parse import quote


def task_segment(task_id: str) -> str:
    segment = quote(task_id, safe="")
    return segment.replace(".", "%2E") if segment in {".", ".."} else segment


def task_path(template: str, task_id: str) -> str:
    try:
        for _, field, spec, conversion in Formatter().parse(template):
            if field is not None and (field != "task_id" or spec or conversion):
                raise ValueError
        return template.format(task_id=task_segment(task_id))
    except (ValueError, TypeError, KeyError, IndexError):
        raise ValueError("无效的 Worker 任务路径模板，仅支持 {task_id} 占位符") from None
