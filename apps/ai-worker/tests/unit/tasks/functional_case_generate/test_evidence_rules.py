"""Only explicit requirements can block a path before semantic review."""

import unittest

from testing_agent_ai_worker.tasks.functional_case_generate.candidate_order import rank_candidates


class CandidateRankingTests(unittest.TestCase):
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
