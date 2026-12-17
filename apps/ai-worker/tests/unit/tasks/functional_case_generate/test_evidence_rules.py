"""Only explicit requirements can block a path before semantic review."""

import unittest

from testing_agent_ai_worker.tasks.functional_case_generate.candidate_order import rank_candidates
from testing_agent_ai_worker.tasks.functional_case_generate.evidence_rules import missing_evidence


def path(*steps):
    return dict(
        test_steps=[a for a, _ in steps],
        expected_results=[r for _, r in steps],
        precondition=["已开启“提醒”，审核通过，处于发布阶段"],
    )


def check(target, context="", action="", expected="", stage=""):
    return dict(target=target, criteria=[(context, action, expected)], stage=stage)


class EvidenceTests(unittest.TestCase):
    def test_stage_in_preconditions_alone_does_not_count(self):
        goal = check("发布时取消", stage="发布")
        self.assertIn("发布", missing_evidence(goal, [path(("点击取消", "成功"))]))
        self.assertIsNone(missing_evidence(goal, [path(("发布时点击取消", "成功"))]))

    def test_direction_requires_explicit_request_and_result(self):
        goal = check("编号递增", expected="编号应递增")
        different = path(("检查编号递增", "生成不同编号"))
        self.assertIn("递增", missing_evidence(goal, [different]))
        self.assertIsNone(missing_evidence(check("编号变化", expected="编号递增"), [different]))
        self.assertIsNone(missing_evidence(check("编号递增", expected="出现新编号"), [different]))
        self.assertIsNone(missing_evidence(goal, [path(("比较", "编号大于上次"))]))

    def test_observation_has_to_fall_between_submission_and_click(self):
        goal = check("未点击“归档”时停留", "审核通过", expected="仍在待归档页")
        read = ("刷新查看", "仍在待归档页")
        submit = ("提交审核通过", "无下游任务")
        advance = ("点击“归档”", "已归档")
        for steps in [(read, submit), (submit, advance, read)]:
            self.assertIn("归档", missing_evidence(goal, [path(*steps)]))
        self.assertIsNone(missing_evidence(goal, [path(submit, read, advance)]))

    def test_switch_and_trigger_in_one_path(self):
        goal = check("开启“提醒”后点击“保存”", action="点击“保存”")
        switch = ("开启“提醒”", "已打开")
        click = ("点击“保存”", "保存成功")
        for paths in [[path(click, switch)], [path(switch), path(click)], [path(click)]]:
            self.assertIn("提醒", missing_evidence(goal, paths))
        self.assertIsNone(missing_evidence(goal, [path(switch, click)]))

    def test_ranking_prioritizes_execution_then_breaks_ties_by_formal_id(self):
        goal = "开启“提醒”后点击“保存”"

        def candidate(key, title, action):
            return dict(caseId=key, title=title, steps=[dict(action=action, expected="保存成功")])

        cases = dict(
            L1=candidate("a", goal, "点击“保存”"),
            L2=candidate("c", "", goal),
            L3=candidate("b", "", goal),
        )
        for items in (cases, dict(reversed(cases.items()))):
            self.assertEqual(rank_candidates(goal, items), ["L3", "L2", "L1"])
