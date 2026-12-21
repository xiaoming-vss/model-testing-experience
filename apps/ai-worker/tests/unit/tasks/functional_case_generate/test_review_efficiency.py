"""Exercise the boundaries where independent model work can safely be omitted."""

import json
import unittest
from unittest.mock import AsyncMock

from testing_agent_ai_worker.tasks.functional_case_generate.coverage_inputs import (
    library_findings,
    verify_matches,
)

from .test_coverage_reconciliation import fresh, stored


def payload(text, field):
    return json.JSONDecoder().raw_decode(text[text.index('{"' + field + '":') :])[0]


def history(size):
    ids = [f"P{i}" for i in range(size)]
    groups = [dict(pointIds=ids, module="账号", findingId="L2")]
    points = {
        k: dict(
            module="账号",
            title="提交",
            entry="提交",
            precondition="编辑",
            assertions=[dict(check="成功")],
        )
        for k in ids
    }
    findings = {f["id"]: f for f in library_findings([stored("a"), stored("b")])}
    return groups, points, findings


class ReviewEfficiencyTests(unittest.IsolatedAsyncioTestCase):
    async def match(self, size, rejected):
        calls = []

        async def review(text, phase):
            if "matches-" in phase:
                match = payload(text, "targets")
                self.assertTrue(
                    all(
                        "assertions" not in row and "entry" in row and "precondition" in row
                        for row in match["targets"].values()
                    )
                )
                self.assertTrue(
                    all("caseSnapshotId" not in c and c["steps"] for c in match["cases"].values())
                )
                targets = match["targets"]
                calls.append(("match", list(targets)))
                return json.dumps(dict(verified=list(targets), gaps={}))
            targets = payload(text, "effectiveDecisions")["targets"]
            self.assertTrue(
                all(v["assertion"] == ["编辑", "提交", "成功"] for v in targets.values())
            )
            calls.append(("proof", list(targets)))
            proofs = {}
            gaps = {}
            for k, v in targets.items():
                if v["case"] == "L1" and k in rejected:
                    gaps[k] = "缺少关键证据"
                else:
                    proofs[k] = [
                        dict(
                            caseId=v["case"],
                            trigger=1,
                            observation=1,
                            triggerQuote="提交",
                            resultQuote="成功",
                        )
                    ]
            return json.dumps(dict(proofs=proofs, gaps=gaps))

        result = await verify_matches(*history(size), review)
        return result, calls

    async def test_primary_complete_skips_unused_alternatives(self):
        groups, calls = await self.match(12, set())
        self.assertEqual(len(calls), 2)
        self.assertEqual(groups[0]["findingId"], "L1")
        self.assertEqual(len(groups[0]["pointIds"]), 12)

    async def test_only_missing_proof_goes_to_next_rank(self):
        groups, calls = await self.match(12, {"E1"})
        self.assertEqual(calls[2], ("match", ["P0#1"]))
        self.assertEqual({g["findingId"]: len(g["pointIds"]) for g in groups}, {"L1": 11, "L2": 1})

    async def test_small_batch_does_not_create_extra_rounds(self):
        groups, calls = await self.match(2, set())
        self.assertEqual(len(calls), 2)
        self.assertEqual(groups[0]["findingId"], "L1")

    async def test_rejected_primary_does_not_suppress_lower_rank_when_all_fail(self):
        requests = []

        async def reject(text, phase):
            ids = list(payload(text, "targets")["targets"])
            requests.extend(ids)
            return json.dumps(dict(verified=[], gaps={k: "不适用" for k in ids}))

        groups = await verify_matches(*history(25), reject)
        self.assertEqual(len(requests), 50)
        self.assertEqual(len(set(requests)), 50)
        self.assertIsNone(groups[0]["findingId"])
        self.assertEqual(len(groups[0]["pointIds"]), 25)


class ConsolidationTests(unittest.IsolatedAsyncioTestCase):
    async def test_single_module_with_two_batches_skips_global_pass(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.case_review import review_cases

        from .fixtures import analysis, material

        bot = AsyncMock()
        bot.__aenter__.return_value = bot
        bot.run.return_value = '{"issues":[]}'
        cases = [dict(fresh(k, k), generationTargetId=k) for k in ["p", "q"]]
        batches = [
            dict(
                targets=[
                    dict(
                        id=c["case_id"],
                        module="登录",
                        pointRefs=c["sourcePoints"],
                        title=c["case_title"],
                    )
                ],
                payload=dict(testPoints=[]),
            )
            for c in cases
        ]
        result, issues = await review_cases(
            cases=cases,
            batches=batches,
            material=material(),
            scope=analysis(),
            factory=lambda **_: bot,
            config_path=None,
            directory=None,
            session_key="one",
            skill_name="cases",
            progress=AsyncMock(),
            media=None,
        )
        self.assertEqual(result, cases)
        self.assertFalse(issues)
        self.assertEqual(bot.run.await_count, 2)
