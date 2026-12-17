"""Isolation and replay across independent task attempts."""

import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock

from testing_agent_ai_worker.tasks.functional_case_generate.batch_checkpoint import BatchCheckpoint
from testing_agent_ai_worker.tasks.functional_case_generate.case_ids import assign_case_ids
from testing_agent_ai_worker.tasks.functional_case_generate.confirmed_rules import with_decisions
from testing_agent_ai_worker.tasks.functional_case_generate.coverage_reconciliation import _approved
from testing_agent_ai_worker.tasks.functional_case_generate.historical_proof import (
    compatible_library,
    prove_claims,
)
from testing_agent_ai_worker.tasks.functional_case_generate.target_audit import checked_disputes
from testing_agent_ai_worker.tasks.functional_case_generate.validation import (
    ValidationContext,
    context,
    generate_validated,
)
from testing_agent_ai_worker.tasks.retention import (
    active_batches,
    remove_batches,
    sweep_model_artifacts,
)

from .test_coverage_reconciliation import fresh, stored


class BatchRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_restart_retains_validated_batches_but_separates_trials(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = AsyncMock(return_value=json.dumps(dict(verified=["g"], gaps={})))
            checked = []

            async def run(identity, prompt):
                ctx = ValidationContext(
                    root / "diagnostics",
                    lambda _: None,
                    checkpoint=BatchCheckpoint(root / "cache", identity),
                )
                token = context.set(ctx)
                try:
                    await generate_validated(
                        stage="target_audit",
                        inputs=prompt,
                        generate=model,
                        post_validate=checked.append,
                    )
                    return assign_case_ids([dict(case_title="登录")])[0]["case_id"]
                finally:
                    context.reset(token)

            a = await run("r1", "a")
            self.assertEqual(a, await run("r1", "a"))
            self.assertEqual(model.await_count, 1)
            self.assertEqual(len(checked), 2)
            await run("r1", "new prompt")
            self.assertNotEqual(a, await run("r2", "a"))
            self.assertEqual(model.await_count, 3)

    def test_old_decisions_are_not_rewritten_or_unconfirmed_claims_promoted(self):
        material = dict(
            sources=[dict(type="user_confirmation", id="reply")],
            materialBlocks=[dict(id="a", sourceId="reply", content=dict(text="退货时退款"))],
        )
        scope = dict(
            testObjects=[
                dict(id="obj", basisStatus="confirmed", description="本轮答复：保留订单"),
                dict(id="unknown", basisStatus="unconfirmed", description="本轮答复：不确定"),
            ]
        )
        projected = with_decisions(material, scope)
        self.assertEqual([i["id"] for i in projected["effectiveDecisions"]], ["a", "obj"])
        self.assertEqual(with_decisions(projected, scope), projected)
        self.assertNotIn("effectiveDecisions", material)

    async def test_conflicting_paths_removed_before_any_later_reuse(self):
        library = [stored("x"), stored("y")]
        review = AsyncMock(
            return_value=json.dumps(dict(verified=["L1"], gaps={"L2": "旧步骤与已确认规则相反"}))
        )
        self.assertEqual(await compatible_library(library, [{"id": "r"}], review), library[:1])
        self.assertEqual(len(library), 2)

    async def test_different_number_is_not_evidence_of_direction(self):
        review = AsyncMock()
        g = dict(context="生成编号", action="再次提交", expected="新编号递增")
        p = dict(title="再次提交编号不同", criteria=[g])
        self.assertEqual(
            await prove_claims({"P1": ("C1", p)}, {"C1": stored("old")}, [], review), {"P1"}
        )
        review.assert_not_awaited()

    async def test_unproven_second_assertion_only_rejects_its_owner(self):
        g = dict(context="记录", action="提交", expected="成功")
        p = dict(title="提交", criteria=[g, g])
        second = dict(title="另一目标", criteria=[g])
        proof = dict(caseId="L1", trigger=1, observation=1, triggerQuote="提交", resultQuote="成功")
        review = AsyncMock(
            return_value=json.dumps(
                dict(
                    proofs={
                        "E1": [proof],
                        "E2": [dict(proof, resultQuote="无此结果")],
                        "E3": [proof],
                    },
                    gaps={},
                )
            )
        )
        self.assertEqual(
            await prove_claims(
                {"P1": ("L1", p), "P2": ("L1", second)}, {"L1": stored("x")}, [], review
            ),
            {"P1"},
        )

    async def test_conflicting_or_missing_claims_do_not_retry_or_reject_a_proven_sibling(self):
        point = dict(title="提交", criteria=[dict(context="记录", action="提交", expected="成功")])
        proof = dict(caseId="L1", trigger=1, observation=1, triggerQuote="提交", resultQuote="成功")
        review = AsyncMock(
            return_value=json.dumps(
                dict(proofs={"E1": [proof], "E2": [proof]}, gaps={"E2": "没有检查保存状态"})
            )
        )
        rejected = await prove_claims(
            {pid: ("L1", point) for pid in ("P1", "P2", "P3")}, {"L1": stored("old")}, [], review
        )
        self.assertEqual(rejected, {"P2", "P3"})
        review.assert_awaited_once()

    async def test_foreign_proof_id_or_invalid_schema_has_one_repair_then_no_credit(self):
        point = dict(title="提交", criteria=[dict(context="记录", action="提交", expected="成功")])
        proof = dict(caseId="L1", trigger=1, observation=1, triggerQuote="提交", resultQuote="成功")
        for reply in (dict(proofs={"E1": [proof]}, gaps={"E99": "未知"}), dict(proofs={}, gaps=[])):
            with self.subTest(reply=reply):
                review = AsyncMock(return_value=json.dumps(reply))
                rejected = await prove_claims(
                    {"P1": ("L1", point)}, {"L1": stored("x")}, [], review
                )
                self.assertEqual(rejected, {"P1"})
                self.assertEqual(review.await_count, 2)

    async def test_one_invalid_transfer_cannot_discard_a_verified_sibling(self):
        pool = {f"N{i}": fresh(str(i), "p") for i in range(1, 5)}
        judge = AsyncMock(
            return_value=json.dumps(
                dict(
                    decisions={
                        "D1": dict(approve=True, steps=[1], reason="满足"),
                        "D2": dict(approve=True, steps=[2], reason="越界"),
                    }
                )
            )
        )
        self.assertEqual(
            await _approved([("N1", "N2"), ("N3", "N4")], pool, judge), [("N1", "N2", [1])]
        )

    def test_bad_step_proof_only_flags_its_point(self):
        proof = dict(caseId="C1", trigger=1, observation=1, triggerQuote="提交", resultQuote="成功")
        inputs = dict(
            points={"p": dict(cases=["C1"]), "q": dict(cases=["C1"])}, cases={"C1": fresh("a", "p")}
        )
        out = dict(proofs={"p": [proof], "q": [dict(proof, observation=2)]}, gaps={})
        self.assertEqual(list(checked_disputes(out, inputs)), ["q"])

    def test_checkpoint_identity_changes_with_skill_and_corruption_fails_closed(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.batch_checkpoint import (
            skill_digest,
        )

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            skills = root / "skills"
            skills.mkdir()
            path = skills / "SKILL.md"
            path.write_text("first")
            identity = skill_digest(skills)
            cache = BatchCheckpoint(root / "cache", identity)
            cache.write("key", "ok")
            path.rename(skills / "reference.md")
            self.assertNotEqual(identity, skill_digest(skills))
            (skills / "reference.md").rename(path)
            path.write_text("second")
            self.assertIsNone(BatchCheckpoint(root / "cache", skill_digest(skills)).read("key"))
            (cache.root / "key.json").write_text("broken")
            self.assertIsNone(BatchCheckpoint(root / "cache", identity).read("key"))

    def test_batch_budget_includes_format_repairs_and_elapsed_time(self):
        from unittest.mock import patch

        from testing_agent_ai_worker.tasks.functional_case_generate.validation import (
            BatchBudget,
            OutputValidationError,
        )

        budget = BatchBudget(remaining=1)
        budget.charge("stage")
        with self.assertRaises(OutputValidationError):
            budget.charge("stage")
        with patch("time.monotonic", return_value=1800), self.assertRaises(OutputValidationError):
            BatchBudget(started=0).charge("stage")

    def test_sweep_preserves_running_batches_and_only_expires_inactive_caches(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspaces = Path(tmp).resolve()
            task = workspaces / "project-p" / "task-t"
            now = datetime.now(UTC)
            later = now + timedelta(days=2)
            with active_batches(task) as root:
                first = BatchCheckpoint(root, "first")
                second = BatchCheckpoint(root, "second")
                first.write("key", "value")
                sweep_model_artifacts(workspaces, later)
                self.assertTrue(first.root.exists())
            remove_batches(task, completed=second.root)
            self.assertFalse(second.root.exists())
            sweep_model_artifacts(workspaces, now)
            self.assertEqual(BatchCheckpoint(root, "first").read("key"), "value")
            outside = workspaces / "outside"
            outside.mkdir()
            link = root / ("a" * 64)
            link.symlink_to(outside)
            sweep_model_artifacts(workspaces, later)
            self.assertFalse(first.root.exists())
            self.assertTrue(link.is_symlink() and outside.exists())
