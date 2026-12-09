"""测试单图谱任务的轮次编排：写用例文件、按批量切分、组装每轮输入与校验产物。

skill `update-test-case-graph` 每轮只接收四个字段（需求、本轮映射、用例文件路径、历史图谱），
用例正文由它自己按 `case_file_path` 查询，因此这里不做任何正文内联。
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any

from testing_agent_ai_worker.tasks.functional_case_generate.validation import validate_output
from testing_agent_ai_worker.tasks.runtime_json import strict_json

GRAPH_SCHEMA_VERSION = "2.0"
# skill 建议的单轮批量起点（不是硬上限），按 case_ids 去重后计数。
GRAPH_BATCH_SIZE = 30
# 本任务在项目工作区下的目录名。
GRAPH_DIR_NAME = "test-case-graph"


def empty_graph() -> dict[str, Any]:
    """空图谱；首轮历史与无可用用例时的产物都是它。"""

    return {"schema_version": GRAPH_SCHEMA_VERSION, "main_paths": [], "edges": []}


def usable_cases(cases: Any) -> tuple[list[dict[str, Any]], list[str]]:
    """筛出可分析用例，返回 (可用用例, 跳过的 case_ids)。

    图谱用例文件要求 `test_steps` 与 `expected_results` 非空；空缺的用例会被跳过，
    因此也不会出现在任何一轮的映射里，否则 skill 的引用校验会失败。
    """

    usable: list[dict[str, Any]] = []
    skipped: list[str] = []
    for case in cases if isinstance(cases, list) else []:
        if not isinstance(case, dict):
            continue
        case_id = str(case.get("case_id") or "")
        if not case_id:
            continue
        if not case.get("test_steps") or not case.get("expected_results"):
            skipped.append(case_id)
            continue
        usable.append(case)
    return usable, skipped


def write_cases_file(run_dir: Path, attempt_id: str, cases: list[dict[str, Any]]) -> Path:
    """写本任务独有的临时用例文件；文件名就是 attempt_id，内容顶层只有 cases。"""

    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / f"{attempt_id}.json"
    path.write_text(json.dumps({"cases": cases}, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def write_round_request(run_dir: Path, index: int, payload: dict[str, Any]) -> Path:
    """写本轮请求文件：skill 的 `validate_graph.py --input` 需要一个可读的输入文件。"""

    path = run_dir / f"round-{index}-request.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def write_round_graph(run_dir: Path, index: int, graph: dict[str, Any]) -> Path:
    """写本轮通过的候选图谱，作为留档与失败重试的依据。"""

    path = run_dir / f"round-{index}-graph.json"
    path.write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def split_batches(links: Any, usable_ids: set[str]) -> list[list[dict[str, Any]]]:
    """把映射切成每轮清单：case_ids 去重后按 GRAPH_BATCH_SIZE 装箱。

    分组只作为装箱边界保留：一轮可以混多个分组，单个分组超过上限时跨轮、
    每轮带同一个 requirement_id；`requirement_id: null` 是未绑定需求用例的分组。
    """

    batches: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    count = 0
    for link in links if isinstance(links, list) else []:
        if not isinstance(link, dict):
            continue
        requirement_id = link.get("requirement_id")
        seen: set[str] = set()
        for case_id in link.get("case_ids") or []:
            if not isinstance(case_id, str) or case_id in seen or case_id not in usable_ids:
                continue
            seen.add(case_id)
            if count == GRAPH_BATCH_SIZE:
                batches.append(current)
                current = []
                count = 0
            item = next(
                (item for item in current if item["requirement_id"] == requirement_id), None
            )
            if item is None:
                item = {"requirement_id": requirement_id, "case_ids": []}
                current.append(item)
            item["case_ids"].append(case_id)
            count += 1
    if current:
        batches.append(current)
    return batches


def build_round_body(
    *,
    payload: dict[str, Any],
    request_path: Path,
    skill_dir: Path,
) -> str:
    """组装本轮 prompt 正文：四个输入字段 + 请求文件与脚本目录的绝对路径。

    正文交给 `run_skill_step` 时它会补上「请先加载本地 skill」前缀，因此这里不重复包装。
    """

    return "\n\n".join(
        [
            json.dumps(payload, ensure_ascii=False, indent=2),
            f"本轮输入已写入 {request_path}，可直接校验："
            f"python3 {skill_dir / 'scripts' / 'validate_graph.py'} "
            f"--input {request_path} --check-input",
            f"用例文件与查询脚本位于 {skill_dir / 'scripts'}，用例文件路径见 case_file_path。",
        ]
    )


def build_retry_suffix(errors: list[str]) -> str:
    """重试时把上一轮的结构校验错误反馈给模型，要求重新输出完整图谱。"""

    detail = "\n".join(f"- {error}" for error in errors[:20])
    return f"\n\n【上一次输出未通过校验，请修正后重新输出完整累计图谱 JSON】\n{detail}"


def read_change_review(path: Path) -> Any:
    """Read only this attempt's optional, bounded, local review file."""
    if path.resolve() != path.absolute():
        raise ValueError("本轮变更复核文件不能使用符号链接或重定向路径")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return {"edge_changes": [], "path_changes": []}
    except OSError:
        raise ValueError("本轮变更复核文件无法读取") from None
    with os.fdopen(fd, "rb") as source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise ValueError("本轮变更复核必须是普通文件")
        data = source.read(256 * 1024 + 1)
    if len(data) > 256 * 1024:
        raise ValueError("本轮变更复核文件超出大小限制")
    try:
        review = strict_json(data.decode("utf-8"))
    except UnicodeError:
        raise ValueError("本轮变更复核必须使用 UTF-8 JSON") from None
    if not isinstance(review, dict):
        raise ValueError("本轮变更复核必须是 JSON 对象")
    return review


def _checked_cases(entries: Any, id_field: str, allowed_case_ids: set[str]) -> dict[str, set[str]]:
    checked = {}
    if not isinstance(entries, list):
        raise ValueError("变更复核分组必须是数组")
    for item in entries:
        if not isinstance(item, dict) or set(item) != {id_field, "reason", "checked_case_ids"}:
            raise ValueError("变更复核条目字段不符合契约")
        item_id, reason, cases = item[id_field], item["reason"], item["checked_case_ids"]
        if (
            not isinstance(item_id, str)
            or not item_id.strip()
            or item_id in checked
            or not isinstance(reason, str)
            or not reason.strip()
            or not isinstance(cases, list)
            or not cases
            or any(not isinstance(case, str) or case not in allowed_case_ids for case in cases)
            or len(set(cases)) != len(cases)
        ):
            raise ValueError("变更复核须包含唯一关系 ID、原因和有效且唯一的 checked_case_ids")
        checked[item_id] = set(cases)
    return checked


def _edge_identity(edge: dict[str, Any]) -> tuple[str, str, str]:
    return edge["from_case_id"], edge["to_case_id"], edge["relation_type"]


def _validate_review(
    existing: dict[str, Any], graph: dict[str, Any], review: Any, allowed_case_ids: set[str]
) -> None:
    if not isinstance(review, dict) or set(review) != {"edge_changes", "path_changes"}:
        raise ValueError("变更复核只接受 edge_changes 和 path_changes")
    edges = {edge["edge_id"]: _edge_identity(edge) for edge in graph["edges"]}
    edges_by_identity = {identity: key for key, identity in edges.items()}
    removed = {}
    for edge in existing["edges"]:
        key, identity = edge["edge_id"], _edge_identity(edge)
        if edges.get(key, identity) != identity or edges_by_identity.get(identity, key) != key:
            raise ValueError("保留的历史边必须沿用 edge_id、端点和类型")
        if key not in edges:
            removed[key] = set(identity[:2])

    paths = {path["path_id"]: path["case_ids"] for path in graph["main_paths"]}
    paths_by_sequence = {tuple(cases): key for key, cases in paths.items()}
    changed = {}
    for path in existing["main_paths"]:
        key, old = path["path_id"], path["case_ids"]
        if paths_by_sequence.get(tuple(old), key) != key:
            raise ValueError("未改变的历史主骨必须沿用 path_id")
        new = paths.get(key, [])
        if new != old:
            if not new:
                changed[key] = {old[0], old[-1]}
            else:
                pairs = set(zip(old, old[1:])) ^ set(zip(new, new[1:]))
                changed[key] = {case for pair in pairs for case in pair}

    for group, id_field, required in (
        ("edge_changes", "edge_id", removed),
        ("path_changes", "path_id", changed),
    ):
        checked = _checked_cases(review[group], id_field, allowed_case_ids)
        if checked.keys() != required.keys():
            raise ValueError(f"{group} 必须逐项对应本轮实际删除或变化的历史关系")
        if any(not cases <= checked[key] for key, cases in required.items()):
            raise ValueError(f"{group} 的 checked_case_ids 必须覆盖受影响端点或变化边界")


def parse_graph_text(
    raw: str,
    allowed_case_ids: set[str],
    existing_graph: dict[str, Any],
    *,
    change_review: Any = None,
) -> dict[str, Any]:
    """Validate the cumulative graph and require local review for changes to history."""
    graph = json.loads(
        validate_output("relation_analysis", str(raw), expected_case_ids=list(allowed_case_ids))
    )
    review = {"edge_changes": [], "path_changes": []} if change_review is None else change_review
    _validate_review(existing_graph, graph, review, allowed_case_ids)
    return graph
