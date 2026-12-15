import json
import unittest

from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.tasks.perf_audit import (
    issues_of,
    patch_rows,
    run_audit,
    validated_edits,
)
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError


class AuditTests(unittest.IsolatedAsyncioTestCase):
    def test_invalid_plan_edits_do_not_discard_other_plans(self):
        original = {"plans": [dict(name="first", stopConditions=["stop"]), dict(name="second")]}
        edits = [
            dict(index=1, path="/name", value="bad", reason="rename"),
            dict(index=1, path="/stopConditions", value=[], reason="drop"),
            dict(index=2, path="/name", value="good", reason="clarify"),
        ]
        result, changes = validated_edits(original, "plans", edits, {1, 2}, json.loads)
        self.assertEqual(result["plans"][0], original["plans"][0])
        self.assertEqual(result["plans"][1]["name"], "good")
        self.assertEqual([item["index"] for item in changes], [2])

    def test_protected_fields_and_unreviewed_targets(self):
        value = {
            "cases": [
                {
                    "planId": "plan",
                    "chains": [{"steps": [{"interfaceId": "a", "checks": [{"op": "eq"}]}]}],
                }
            ]
        }
        for index, path in [
            (1, "/planId"),
            (1, "/chains/0/steps/0/interfaceId"),
            (1, "/chains/0/steps/0/checks"),
            (2, "/name"),
        ]:
            with self.assertRaises(ModelContractError):
                patch_rows(
                    value,
                    "cases",
                    [dict(index=index, path=path, value=[], reason="test")],
                    {1},
                    lambda x: None,
                )
        with self.assertRaises(ModelContractError):
            issues_of('{"reviewed":[1,1],"issues":[]}', 2)

    async def test_independent_rounds_preserve_parent_and_validate_changes(self):
        calls = []
        value = dict(
            scenarios=[dict(id="a", name="before", interfaceIds=["a"], dataNeeds=[])], gaps=[]
        )
        src = dict(interfaces=[])

        async def call(phase, prompt, check):
            calls.append(phase)
            if phase == "fix":
                data = dict(edits=[dict(index=1, path="/name", value="after", reason="correct")])
            elif phase == "review":
                data = dict(
                    reviewed=[1],
                    issues=[
                        dict(index=1, kind="fix", reason="bad", action="rename"),
                        dict(index=1, kind="upstream", reason="scope", action="confirm"),
                        dict(index=1, kind="human", reason="goal", action="confirm"),
                    ],
                )
            else:
                self.assertNotIn("rename", prompt)
                data = dict(reviewed=[1], issues=[])
            raw = json.dumps(data)
            check(raw)
            return raw

        output, report = await run_audit("perf_scenarios", src, value, json.loads, call)
        self.assertEqual(calls, ["review", "fix", "verify"])
        self.assertEqual(output["scenarios"][0]["name"], "after")
        self.assertEqual(value["scenarios"][0]["name"], "before")
        self.assertEqual(report["status"], "verified")
        self.assertEqual(len(report["changes"]), 1)
        self.assertEqual([x["kind"] for x in report["remaining"]], ["upstream", "human"])

    async def test_incomplete_review_is_never_a_pass(self):
        async def fail(*args):
            raise UserFacingError("incomplete")

        value = dict(
            scenarios=[dict(id="a", name="before", interfaceIds=["a"], dataNeeds=[])], gaps=[]
        )
        output, report = await run_audit(
            "perf_scenarios", dict(interfaces=[]), value, json.loads, fail
        )
        self.assertEqual(output, value)
        self.assertEqual(report["status"], "incomplete")
