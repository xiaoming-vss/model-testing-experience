"""The prompt budget must not weaken traceability, historical proof or cross-module checks."""

import copy
import itertools
import json
import unittest

from testing_agent_ai_worker.tasks.functional_case_generate.prompt_scope import (
    global_windows,
    material_view,
    planning_view,
    target_chunks,
)

from .test_coverage_reconciliation import stored


class PromptScopeTests(unittest.TestCase):
    def test_raw_text_and_confirmations_survive_projection(self):
        material = dict(
            sources=[dict(id="u", type="user_confirmation")],
            materialBlocks=[
                dict(
                    id=k,
                    kind="paragraph",
                    content={"text": k},
                    sourceId="u" if k == "user" else "doc",
                    locator="file",
                    parentId="parent" if k == "b" else None,
                )
                for k in ["a", "b", "parent", "user", "extra", "c"]
            ],
            functions=[dict(id="all", sections=[])],
            effectiveDecisions=[dict(id="user")],
            questions=[dict(id="q")],
        )
        before = copy.deepcopy(material)
        view = material_view(
            material,
            [
                dict(materialBlockIds=["a"]),
                dict(criteria=[dict(materialBlockIds=["b"])]),
                dict(sourceBlockIds=["c"]),
            ],
        )
        self.assertEqual(material, before)
        self.assertEqual(
            [b["content"] for b in view["materialBlocks"]],
            [b["content"] for b in before["materialBlocks"]],
        )
        for key in ["effectiveDecisions", "functions", "questions"]:
            self.assertEqual(view[key], before[key])
        for i, b in enumerate(view["materialBlocks"]):
            if b["id"] == "extra":
                self.assertNotIn("locator", b)
            else:
                self.assertEqual(b, before["materialBlocks"][i])

    def test_planner_keeps_preferred_and_history_exposes_rest_only_as_index(self):
        rows = [dict(id="P1", preferred=["L1"])]
        findings = [dict(id=k, decision="reuse", case=stored(k)) for k in ("L1", "L2", "F1")]
        findings[1]["case"]["steps"][0]["action"] = "未选中" * 500
        findings[2].update(decision="modify")
        payload = dict(material={}, findings=findings, points=rows)
        before = copy.deepcopy(payload)
        compact = planning_view(payload, rows, budget=1)
        self.assertEqual(payload, before)
        self.assertEqual([f["id"] for f in compact["findings"]], ["L1", "F1"])
        self.assertEqual([f["id"] for f in compact["libraryIndex"]], ["L2"])
        self.assertNotIn("未选中", json.dumps(compact, ensure_ascii=False))
        self.assertEqual(compact["findings"][1]["case"]["steps"][0]["expected"], "成功")
        self.assertEqual(planning_view(payload, rows, budget=100000), payload)

    def test_output_density_and_order_keep_target_atomic(self):
        targets = [dict(id=str(i), criteria=[{}] * n) for i, n in enumerate((20, 20, 20, 80, 1))]
        chunks = list(target_chunks(targets))
        self.assertEqual([len(c) for c in chunks], [2, 1, 1, 1])
        self.assertEqual([t for c in chunks for t in c], targets)

    def test_global_windows_cover_every_cross_module_pair_including_oversize(self):
        targets = [dict(id=str(i), module=str(i % 3), title="目标") for i in range(13)]
        costs = {t["id"]: 3 for t in targets}
        costs["0"] = 50
        windows = global_windows(targets, costs, budget=18)
        self.assertGreater(len(windows), 1)
        for a, b in itertools.combinations(targets, 2):
            pair = {a["id"], b["id"]}
            if a["module"] != b["module"]:
                self.assertTrue(any(pair <= window for window in windows), pair)
        for window in windows:
            self.assertGreater(len({targets[int(k)]["module"] for k in window}), 1)
            if "0" not in window:
                self.assertLessEqual(sum(costs[k] for k in window), 18)

    def test_cross_module_index_preserves_path_order_and_distinct_sources(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.prompt_scope import (
            cross_module_index,
        )

        from .test_coverage_reconciliation import fresh

        point = dict(
            id="p",
            name="另一个入口",
            materialBlockIds=["b"],
            confirmedCriteria={"expectedResult": "保留"},
        )
        target = dict(
            id="t",
            title="提交",
            module="账号",
            pointRefs=[dict(stage="case_names", pointId="p")],
            criteria=[dict(id="G", context="编辑", action="提交", expected="保留")],
        )
        rows = [dict(fresh(k, "p"), generationTargetId="t") for k in ["c1", "c2"]]
        rows[1]["sourcePoints"].append(dict(stage="material", pointId="extra"))
        before = copy.deepcopy(rows)
        index, weights = cross_module_index([target], [point], rows)
        self.assertEqual(index["testPoints"], [point])
        self.assertEqual(index["targets"][0]["criteria"], [["编辑", "提交", "保留"]])
        self.assertGreater(weights["t"], 0)
        for path, original in zip(index["cases"], before, strict=True):
            for field in (
                "case_id",
                "case_title",
                "test_steps",
                "expected_results",
                "precondition",
            ):
                self.assertEqual(path[field], original[field])
            self.assertEqual(
                path.get("sourcePoints", target["pointRefs"]), original["sourcePoints"]
            )
        self.assertEqual(rows, before)


class PacingTests(unittest.IsolatedAsyncioTestCase):
    async def test_priority_keeps_results_in_order_and_obeys_shared_limit(self):
        import asyncio
        from pathlib import Path
        from threading import BoundedSemaphore

        from testing_agent_ai_worker.tasks.functional_case_generate.case_review import _parallel
        from testing_agent_ai_worker.tasks.functional_case_generate.validation import (
            ValidationContext,
            context,
        )

        limiter = BoundedSemaphore(1)
        token = context.set(ValidationContext(Path("."), lambda _: None, review_limiter=limiter))
        started = []

        async def job(k):
            self.assertFalse(limiter.acquire(False))
            started.append(k)
            await asyncio.sleep(0)
            return [dict(n=k)]

        try:
            results = await asyncio.wait_for(
                _parallel([(w, lambda i=i: job(i)) for i, w in enumerate([1, 3, 2])]), 2
            )
        finally:
            context.reset(token)
        self.assertEqual(started[0], 1)
        self.assertEqual([r[0]["n"] for r in results], [0, 1, 2])
        self.assertTrue(limiter.acquire(False))

    async def test_review_and_repairs_obey_task_and_process_capacity(self):
        import asyncio
        from pathlib import Path
        from threading import BoundedSemaphore

        from testing_agent_ai_worker.tasks.functional_case_generate.case_review import _parallel
        from testing_agent_ai_worker.tasks.functional_case_generate.validation import (
            ValidationContext,
            context,
        )

        for task_cap, global_cap in [(1, 4), (4, 5), (6, 5)]:
            token = context.set(
                ValidationContext(
                    Path("."),
                    lambda _: None,
                    review_concurrency=task_cap,
                    review_limiter=BoundedSemaphore(global_cap),
                )
            )
            active = peak = 0

            async def work():
                nonlocal active, peak
                active += 1
                peak = max(peak, active)
                await asyncio.sleep(0)
                active -= 1
                return []

            try:
                await _parallel([(1, work)] * 7)
                self.assertEqual(peak, min(task_cap, global_cap))
            finally:
                context.reset(token)

    async def test_aborted_review_releases_global_slots(self):
        import asyncio
        from pathlib import Path
        from threading import BoundedSemaphore

        from testing_agent_ai_worker.tasks.functional_case_generate.case_review import _parallel
        from testing_agent_ai_worker.tasks.functional_case_generate.validation import (
            ValidationContext,
            context,
        )

        limiter = BoundedSemaphore(2)
        token = context.set(ValidationContext(Path("."), lambda _: None, review_limiter=limiter))
        ready = asyncio.Event()
        active = 0

        async def wait():
            nonlocal active
            active += 1
            if active == 2:
                ready.set()
            try:
                await asyncio.Event().wait()
            finally:
                active -= 1

        try:
            task = asyncio.create_task(_parallel([(1, wait)] * 4))
            await asyncio.wait_for(ready.wait(), 1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        finally:
            context.reset(token)
        self.assertEqual(active, 0)
        self.assertTrue(limiter.acquire(False))
        self.assertTrue(limiter.acquire(False))

    async def test_only_changed_target_repaired_in_module_with_unchanged_sibling(self):
        from unittest.mock import AsyncMock

        from testing_agent_ai_worker.tasks.functional_case_generate.case_review import review_cases

        from .fixtures import analysis, case, material
        from .test_coverage_reconciliation import fresh

        bot = AsyncMock()
        bot.__aenter__.return_value = bot
        rows = [dict(fresh(key, key), generationTargetId=key) for key in ("a", "b")]
        targets = [
            dict(id=c["case_id"], title=c["case_title"], module="登录", pointRefs=c["sourcePoints"])
            for c in rows
        ]
        batches = [dict(model_name="登录", targets=targets, payload=dict(testPoints=[]))]
        seen = []

        async def run(prompt, *, session_key):
            data = json.JSONDecoder().raw_decode(prompt[prompt.index('{"material":') :])[0]
            seen.append([c["generationTargetId"] for c in data["cases"]])
            if ":detailed_cases:" in session_key:
                return json.dumps(dict(cases=[dict(case("改后"), generationTargetId="b")]))
            return json.dumps(
                dict(
                    issues=[
                        dict(
                            kind="missing_preparation",
                            caseIds=["b"],
                            testPointIds=["b"],
                            issue="补充初态",
                            impact="不可执行",
                            suggestion="补充",
                            materialBlockIds=[],
                            materialQuestionIds=[],
                            scopeQuestionIds=[],
                            testObjectIds=[],
                            impactAreaIds=[],
                            riskIds=[],
                        )
                    ]
                )
            )

        bot.run.side_effect = run
        result, issues = await review_cases(
            cases=rows,
            batches=batches,
            material=material(),
            scope=analysis(),
            factory=lambda **_: bot,
            config_path=None,
            directory=None,
            session_key="x",
            skill_name="cases",
            progress=AsyncMock(),
            media=None,
        )
        self.assertEqual(seen, [["a", "b"], ["b"]])
        self.assertEqual(result[0], rows[0])
        self.assertEqual(result[1]["case_title"], "改后")
        self.assertTrue(issues)

    async def test_index_nomination_requires_full_case_verification(self):
        from unittest.mock import AsyncMock

        from testing_agent_ai_worker.tasks.functional_case_generate.case_planning import (
            plan_case_generation,
        )

        bot = AsyncMock()
        bot.__aenter__.return_value = bot
        library = [stored(str(i)) for i in range(5)]
        library[-1]["steps"][0]["expected"] = "仅索引用例的完整预期"

        async def run(prompt, *, session_key):
            if session_key.endswith(":case_planning"):
                self.assertIn("libraryIndex", prompt)
                self.assertNotIn("仅索引用例的完整预期", prompt)
                return json.dumps(
                    dict(
                        groups=[dict(module="登录", pointIds=["P1"], findingId="L5", reason="提名")]
                    )
                )
            self.assertIn("仅索引用例的完整预期", prompt)
            data = json.JSONDecoder().raw_decode(prompt[prompt.index('{"targets":') :])[0]
            return json.dumps(dict(verified=[], gaps={k: "不匹配" for k in data["targets"]}))

        bot.run.side_effect = run
        plan = await plan_case_generation(
            functional=[
                dict(title="提交", module="登录", ref=dict(stage="case_names", pointId="p"))
            ],
            material=json.dumps({"extra": "a" * 58000}),
            history={"currentCases": library},
            factory=lambda **_: bot,
            config_path=None,
            workspace=None,
            session_key="s",
        )
        self.assertEqual(len(plan.targets), 1)
        self.assertFalse(plan.findings)

    async def test_compact_cross_module_issue_by_point_only_uses_full_sources(self):
        from unittest.mock import AsyncMock

        from testing_agent_ai_worker.tasks.functional_case_generate.case_review import review_cases
        from testing_agent_ai_worker.tasks.functional_case_generate.validation import (
            OutputValidationError,
        )

        from .fixtures import analysis, material
        from .test_coverage_reconciliation import fresh

        bot = AsyncMock()
        bot.__aenter__.return_value = bot
        rows = [
            dict(fresh(str(i), str(i)), generationTargetId=str(i), case_module=str(i % 2))
            for i in range(14)
        ]
        batches = [
            dict(
                model_name=k,
                targets=[
                    dict(
                        id=c["case_id"],
                        module=k,
                        title=c["case_title"],
                        pointRefs=c["sourcePoints"],
                    )
                    for c in rows
                    if c["case_module"] == k
                ],
                payload=dict(testPoints=[]),
            )
            for k in ["0", "1"]
        ]

        async def run(prompt, **kw):
            if '"reviewScope":"global"' not in prompt.replace(" ", ""):
                return '{"issues":[]}'
            data = json.JSONDecoder().raw_decode(prompt[prompt.index('{"material":') :])[0]
            self.assertEqual(data["cases"][0]["case_id"], "C1")
            return json.dumps(
                dict(
                    issues=[
                        dict(
                            kind="clarification",
                            caseIds=[],
                            testPointIds=["0", "1"],
                            issue="状态冲突",
                            impact="无法验收",
                            suggestion="请确认",
                            materialBlockIds=[],
                            materialQuestionIds=[],
                            scopeQuestionIds=[],
                            testObjectIds=[],
                            impactAreaIds=[],
                            riskIds=[],
                        )
                    ]
                )
            )

        bot.run.side_effect = run
        with self.assertRaisesRegex(OutputValidationError, "状态冲突"):
            await review_cases(
                cases=rows,
                batches=batches,
                material=material(),
                scope=analysis(),
                factory=lambda **_: bot,
                config_path=None,
                directory=None,
                session_key="x",
                skill_name="cases",
                progress=AsyncMock(),
                media=None,
            )
