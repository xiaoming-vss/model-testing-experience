"""Regression measurements distinguish missing evidence from successful checks."""

import json
import tempfile
import unittest
from pathlib import Path

from scripts.functional_regression.compare import compare, totals
from scripts.functional_regression.evaluate import (
    measure,
    paths,
    reuse_stability,
    search,
    summarize,
)
from scripts.functional_regression.suite import MANIFEST


class FunctionalRegressionTests(unittest.TestCase):
    def test_all_trials_pinned(self):
        manifest = json.loads(MANIFEST.read_text())
        self.assertEqual(manifest["repetitions"], 3)
        self.assertEqual(len(manifest["samples"]), 4)
        for spec in manifest["samples"].values():
            self.assertEqual(len(set(spec["focus"])), 16)
            self.assertEqual(len(spec["sha256"]), 64)
            self.assertEqual(len(spec["referenceSha256"]), 64)

    def test_retired_excluded_and_draft_steps_used(self):
        path = {
            "title": "标题",
            "preconditions": [],
            "steps": [{"action": "打开", "expected": "完成"}],
        }
        result = {
            "cases": [],
            "historicalCaseFindings": [
                {
                    "caseId": "a",
                    "decision": "modify",
                    "original": {},
                    "draft": path,
                    "pointRefs": [],
                },
                {"caseId": "b", "decision": "invalidate", "original": path},
                {"caseId": "c", "decision": "needs_confirmation", "original": path},
            ],
        }
        self.assertEqual(paths(result)["a"]["steps"], [("打开", "完成")])
        self.assertEqual(list(paths(result)), ["a"])

    def test_titles_and_different_initial_conditions_not_exact_duplicates(self):
        a = {"title": "保存", "pre": ["账号一"], "steps": [("提交", "成功")]}
        b = dict(a, pre=["账号二"])
        c = dict(a, title="再次保存")
        pairs, matches = search({"a": a, "b": b, "c": c}, {"p": "保存"})
        self.assertEqual(
            [(r["left"], r["right"]) for r in pairs if r["exact"]], [("a", "c")]
        )
        self.assertTrue(any(r["title"] and not r["exact"] for r in pairs))
        self.assertEqual(len(matches["p"]), 3)

    def test_partial_results_cannot_produce_stability_claim(self):
        with tempfile.TemporaryDirectory() as folder:
            row = measure(Path(folder), {}, {})
            self.assertEqual(row["missing"], "case_names")
            self.assertEqual(summarize([row, {}, {}]), {"complete": 2})
            (Path(folder) / "case_names.json").write_text("{}")
            with self.assertRaises(ValueError):
                measure(Path(folder), {}, {})

    def test_same_counts_can_hide_different_references(self):
        runs = [{"decisions": {i: "reuse"}, "exactPaths": [i]} for i in ["a", "b", "a"]]
        stats = summarize(runs)
        self.assertEqual(stats["commonReferences"], (0, 2))
        self.assertEqual(len(stats["changed"]), 2)

    def test_resume_only_a_failed_stage_with_original_input_and_output(self):
        from scripts.functional_regression.suite import resume_from, sha

        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            log = folder / "events.jsonl"
            case_names = folder / "case_names.json"
            case_names.write_text("[]")
            spec = {"sha256": "original"}
            events = [
                {"event": "begin", "source": "original"},
                {
                    "event": "complete",
                    "stage": "case_names",
                    "digest": sha(case_names.read_bytes()),
                },
                {"event": "failure", "stage": "detailed_cases"},
            ]
            log.write_text("\n".join(map(json.dumps, events)))
            self.assertEqual(resume_from(folder, spec), "detailed_cases")
            with self.assertRaises(ValueError):
                resume_from(folder, {"sha256": "modified"})
            case_names.write_text("{}")
            with self.assertRaises(ValueError):
                resume_from(folder, spec)

    def test_budget_and_paired_observations_exclude_incomplete_trials(self):
        path = MANIFEST.with_name("2026-12-16-functional-regression-results.json")
        before = json.loads(path.read_text())
        after = json.loads(path.read_text())
        after["labels"][1] = {"trial": 2, "complete": False}
        result = compare(before, after)
        self.assertEqual(result["before"]["all"]["first"], 1)
        self.assertEqual(result["before"]["all"]["withinOneRestart"], 3)
        self.assertEqual(result["before"]["all"]["completed"], 5)
        self.assertEqual(result["after"]["all"]["first"], 0)
        self.assertEqual(result["before"]["paired"], result["after"]["paired"])
        self.assertEqual(result["after"]["paired"]["trials"], 4)
        self.assertNotIn("exactPairs", totals([{"complete": False}]))
        after["labels"][1]["trial"] = 3
        with self.assertRaises(ValueError):
            compare(before, after)

    def test_reuse_excludes_drafts_and_incomplete_runs(self):
        a = {"decisions": {"a": "reuse", "b": "modify", "c": "reuse"}}
        b = {"decisions": {"a": "reuse", "b": "modify", "d": "reuse"}}
        missing = {"missing": "detailed_cases"}
        self.assertEqual(
            reuse_stability([a, b, missing]),
            {"observations": 2, "common": 1, "union": 3, "jaccard": 1 / 3},
        )
        self.assertNotIn("jaccard", reuse_stability([a, missing, missing]))
        self.assertIsNone(
            reuse_stability([{"decisions": {}}, {"decisions": {"a": "modify"}}])[
                "jaccard"
            ]
        )
