"""Necessary evidence for explicit temporal and comparative checks, never a verdict of coverage."""

import re
from collections.abc import Iterable

_STAY = re.compile(r"(?:停留|保持|仍(?:然)?(?:处于|在|为)|状态未变|阶段不变)")
_TRANSITION = re.compile(r"(?:核验|审核|审批|校验)(?:结果)?(?:已|为|为“|选择“)?通过")
_STOP = re.compile(r"(?:未|不|尚未)点击[“「\"]([^”」\"]+)[”」\"]")
_SWITCH = re.compile(r"(开启|关闭|启用|禁用)[“「\"]([^”」\"]+)[”」\"]")
_CLICK = re.compile(r"^(?:由人)?(?:点击|单击)[“「\"]([^”」\"]+)[”」\"]")
_DIRECTIONS = {
    "递增": re.compile(r"递增|大于|更大|高于|增加|上升|变大|升序|增大|新版本号.*>|[+＋]\s*1"),
    "递减": re.compile(r"递减|小于|更小|低于|减少|下降|变小|降序|减小|新版本号.*<|[-－]\s*1"),
}


def _holds_before(steps: list[tuple[str, str]], button: str) -> bool:
    changed = False
    for action, result in steps:
        if re.search(r"(?<![不未勿])点击[“「\"]?" + re.escape(button), action):
            break
        if _TRANSITION.search(action) and not re.search(r"(?:未|不)通过", action):
            changed = True
        if (
            changed
            and _STAY.search(result)
            and re.search(r"查看|检查|确认|核对|回读|读取|刷新|重开|观察|查询", action)
        ):
            return True
    return False


def _switch_path(steps: list[tuple[str, str]], switch: re.Match, button: str) -> bool:
    operation, word = switch.groups()
    enabled = False
    for action, _ in steps:
        if (
            word in action
            and re.search(r"(?<![未不])" + operation, action)
            and not re.search(r"已" + operation + "|处于" + operation, action)
        ):
            enabled = True
        if (
            enabled
            and button in action
            and re.search(r"(?<![未不])(?:点击|单击|触发|发起)", action)
        ):
            return True
    return False


def missing_evidence(check: dict, paths: Iterable[dict]) -> str | None:
    """Require one ordered path. A matching phrase still needs independent semantic review."""
    target = check["target"].split("】")[-1]
    bodies = [list(zip(c["test_steps"], c["expected_results"], strict=True)) for c in paths]
    stage = check["stage"]
    if stage and not any(
        stage in action or stage in result for steps in bodies for action, result in steps
    ):
        return f"缺少{stage}阶段的直接操作和同号预期。请在该阶段实际触发目标，并回读同一对象的当前阶段及下游结果。"
    for context, action, expected in check["criteria"]:
        for direction, pattern in _DIRECTIONS.items():
            if (
                direction in target
                and direction in expected
                and not any(pattern.search(result) for steps in bodies for _, result in steps)
            ):
                return f"缺少相对原值{direction}的结果证据。先记录基线，实际触发后比较新旧值。名称不同或仅新增一项不能证明方向，不要求固定步长或格式。"
        stop = _STOP.search(target)
        if stop and _TRANSITION.search(context) and _STAY.search(expected):
            if not any(_holds_before(steps, stop[1]) for steps in bodies):
                return f"须实际提交通过，在通过后、未点击“{stop[1]}”期间刷新并回读同一对象仍停留在原阶段。变更前状态和后台未下发均不能代替该观察。"
        switch = _SWITCH.search(target)
        click = _CLICK.search(action)
        if switch and click and click[1] in target and "后" in target:
            if not any(_switch_path(steps, switch, click[1]) for steps in bodies):
                return f"须在同一对象上实际{switch[1]}“{switch[2]}”，随后点击“{click[1]}”并在目标入口回读结果，不能用预设状态代替。"
    return None


def binding_conflict(goal: dict, action: str, expected: str) -> str | None:
    """Veto explicit contradictions only. A matching label alone never grants coverage."""
    for noun in ("设备", "用户", "账号", "订单", "任务", "记录"):
        pattern = rf"{noun}\s*([A-Z](?:\d+)?)(?![a-zA-Z0-9_-])"
        required = set(re.findall(pattern, goal["action"]))
        actual = set(re.findall(pattern, action) or re.findall(pattern, expected))
        if len(required) == 1 and actual and actual.isdisjoint(required):
            return f"条件指定的{noun}与步骤操作或观察的对象不一致"
    result = goal["expected"]
    if "按钮" in result and ("数量" in result or "括号" in result):
        counts = set(re.findall(r"(?<![\d.])(\d+)\s*台", result))
        displayed = set(re.findall(r"[（(]\s*(\d+)\s*[）)]", expected))
        if len(counts) == len(displayed) == 1 and counts != displayed:
            return "按钮数量与条件要求不一致，请核对触发后的观察时点"
    return None
