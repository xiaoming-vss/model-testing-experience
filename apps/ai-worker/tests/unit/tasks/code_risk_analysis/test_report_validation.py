import tempfile
import unittest
from pathlib import Path

import yaml

from testing_agent_ai_worker.models.task import RepositoryBinding
from testing_agent_ai_worker.tasks.code_risk_analysis.report_validation import (
    RiskReportValidationError,
    validate_risk_report,
)
from testing_agent_ai_worker.tasks.code_risk_analysis.workspace import CodeWorkspace, RepoWorkspace


class ReportValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        code = root / "code"
        repo_path = code / "repo"
        (repo_path / "src").mkdir(parents=True)
        (repo_path / "src" / "login.py").write_text("x", encoding="utf-8")
        binding = RepositoryBinding.model_validate(
            {
                "bindingId": "b1",
                "repositoryId": "repo-1",
                "branch": "feature/login",
                "baselineBranch": "main",
            }
        )
        self.workspace = CodeWorkspace(
            run_root=root,
            code_root=code,
            repositories=[
                RepoWorkspace(
                    binding=binding,
                    path=repo_path,
                    base_commit="base",
                    head_commit="head",
                    changed_files=["src/login.py"],
                    diff_files=[],
                    files_changed=1,
                    additions=1,
                    deletions=0,
                )
            ],
        )
        self.report = {"changeOverview": {}, "risks": [], "affectedCases": [], "coverageGaps": []}

    def tearDown(self):
        self.temp.cleanup()

    def validate(self, report):
        return validate_risk_report(
            yaml.safe_dump(report), self.workspace, expected_case_ids={"c1"}
        )

    def test_accepts_empty_sections_and_optional_fields_can_be_omitted(self):
        self.assertEqual(self.report, self.validate(self.report))

        self.report["risks"] = [
            {"level": "high", "reason": "auth changed", "evidence": ["login contract"]}
        ]
        self.report["affectedCases"] = [{"caseId": "c1", "impact": "changed"}]
        self.report["coverageGaps"] = [{"gap": "missing failure path", "suggestion": "add test"}]

        self.assertEqual(self.report, self.validate(self.report))

    def test_requires_all_four_sections(self):
        for section in self.report:
            report = self.report.copy()
            del report[section]
            with (
                self.subTest(section=section),
                self.assertRaises(RiskReportValidationError) as error,
            ):
                self.validate(report)
            self.assertEqual("required", error.exception.issues[0]["code"])

    def test_rejects_model_receipt_fields(self):
        for field, value in (("repositories", []), ("analyzedAt", "2026-12-10T12:00:00Z")):
            with self.subTest(field=field), self.assertRaises(RiskReportValidationError) as error:
                self.validate({**self.report, field: value})
            self.assertEqual("additionalProperties", error.exception.issues[0]["code"])

    def test_requires_non_empty_evidence_array_of_non_empty_strings(self):
        for fields, code, path in (
            ({}, "required", "risks.0"),
            ({"evidence": []}, "minItems", "risks.0.evidence"),
            ({"evidence": "login contract"}, "type", "risks.0.evidence"),
            ({"evidence": ["login contract", ""]}, "minLength", "risks.0.evidence.1"),
            ({"evidence": [42]}, "type", "risks.0.evidence.0"),
        ):
            with self.subTest(fields=fields), self.assertRaises(RiskReportValidationError) as error:
                self.report["risks"] = [{"level": "high", "reason": "auth changed", **fields}]
                self.validate(self.report)
            self.assertEqual(code, error.exception.issues[0]["code"])
            self.assertEqual(path, error.exception.issues[0]["path"])

    def test_accepts_known_path_and_rejects_missing_or_outside_path(self):
        risk = {
            "level": "high",
            "reason": "auth changed",
            "evidence": ["login contract"],
            "location": "src/login.py",
            "impact": "login",
        }
        self.report["risks"] = [risk]
        self.assertEqual(self.report, self.validate(self.report))

        real_path = self.workspace.repositories[0].path / "src" / "login.py"
        for location in ("src/unknown.py", "../repo/src/login.py", str(real_path)):
            with (
                self.subTest(location=location),
                self.assertRaises(RiskReportValidationError) as error,
            ):
                risk["location"] = location
                self.validate(self.report)
            self.assertEqual("unknown_path", error.exception.issues[0]["code"])

    def test_rejects_unknown_case_id(self):
        self.report["affectedCases"] = [{"caseId": "unknown", "impact": "changed"}]
        with self.assertRaises(RiskReportValidationError) as error:
            self.validate(self.report)
        self.assertEqual("unknown_case_id", error.exception.issues[0]["code"])
