"""Keep unresolved point identities outside the executable candidate and its evidence."""

import re

from .step_evidence import evidence_row, point_assertions
from .target_batches import scoped_batch
from .validation import OutputValidationError


class ReviewDispute(OutputValidationError):
    def __init__(self, message: str, issues: list[dict], cases: list[dict]):
        super().__init__(message)
        self.issues = issues
        self.cases = cases


class RecheckPoints(Exception):
    """A strictly smaller set of active points needs review against the frozen plan."""


def _ids(rows: list[dict]) -> set[str]:
    return {r["pointId"] for r in rows if r["stage"] == "case_names"}


class PointDisputes:
    def __init__(self, artifact: dict, pending: dict[str, dict]):
        self.points = {p["id"]: p for p in artifact["testPoints"]}
        self.assertions = point_assertions(artifact)
        self.pending = pending

    def _record(self, ids: set[str], reason: str, origin: str) -> bool:
        if not ids or not ids <= self.points.keys() or not reason.strip():
            return False
        if any(self.points[k].get("confirmedCriteria", {}).get("expectedResult") for k in ids):
            return False
        for pid in sorted(ids):
            self.pending[pid] = dict(
                pointId=pid,
                title=self.points[pid]["title"],
                reason=reason,
                origin=origin,
                assertionIds=[
                    g["id"] for g in self.points[pid]["assertions"] if "exclusionReason" not in g
                ],
            )
        return True

    @staticmethod
    def locate(batch: dict, reason: str) -> set[str]:
        refs = {p["id"] for p in batch["payload"]["testPoints"]}
        # Read the declared scope before the explanation, which can mention
        # unrelated points for comparison. Accept an exact assertion owner too.
        body = reason.split("：\n", 1)[-1].strip()
        first = body.splitlines()[0] if body else ""

        def mentioned(key: str, text: str) -> bool:
            return (
                re.search(r"(?<![A-Za-z0-9_-])" + re.escape(key) + r"(?![A-Za-z0-9_-])", text)
                is not None
            )

        ids = {k for k in refs if mentioned(k, first)}
        if not ids:
            ids = {k for k in refs if mentioned(k, body)}
        if not ids and not re.search(r"(?<![A-Za-z0-9_-])tp-\d+", body):
            if not ids and len(refs) == 1 and body:
                ids = refs
        return ids

    def from_generation(self, batch: dict, reason: str) -> bool:
        ids = self.locate(batch, reason)
        return bool(ids - self.pending.keys()) and self._record(ids, reason, "generation")

    def from_review(self, error: ReviewDispute) -> None:
        before = len(self.pending)
        paths = {c["case_id"]: _ids(c["sourcePoints"]) for c in error.cases}
        for issue in error.issues:
            ids = set(issue["testPointIds"])
            if not ids:
                for cid in issue["caseIds"]:
                    if len(paths[cid]) != 1:
                        raise error
                    ids.update(paths[cid])
            if not self._record(ids, issue["issue"] + " " + issue["suggestion"], "review"):
                raise error
        if len(self.pending) == before or len(self.pending) == len(self.points):
            raise error

    def narrow(self, batch: dict) -> dict:
        """Rebuild a mixed target from its remaining actual sources, never relabel a draft."""
        kept = []
        for target in batch["targets"]:
            refs = target["pointRefs"]
            if not _ids(refs).intersection(self.pending):
                kept.append(target)
                continue
            if any(r["stage"] != "case_names" for r in refs):
                raise OutputValidationError("历史补测依赖存在争议，须确认后再生成")
            active = [r for r in refs if r["pointId"] not in self.pending]
            if not active:
                continue
            titles = [self.points[r["pointId"]]["title"] for r in active]
            assertions = [
                g for g in target.get("assertions", []) if g["pointId"] not in self.pending
            ]
            kept.append(
                dict(target, title="；".join(titles), pointRefs=active, assertions=assertions)
            )
        return scoped_batch(batch, kept)

    def active(self, artifact: dict) -> dict:
        points = [p for p in artifact["testPoints"] if p["id"] not in self.pending]
        if not points:
            raise OutputValidationError("全部测试点均需确认，请先补充业务依据")
        return dict(artifact, testPoints=points)

    def attach(self, content: dict) -> None:
        if not self.pending:
            return
        covered = {pid for c in content["cases"] for pid in _ids(c.get("sourcePoints", []))}
        for f in content.get("historicalCaseFindings", []):
            covered.update(_ids(f["pointRefs"]))
        if covered.intersection(self.pending) or not covered:
            raise OutputValidationError("待确认测试点不能计入可执行覆盖")
        content["pendingTestPoints"] = [self.pending[k] for k in self.points if k in self.pending]
        evidence = {r["assertionId"]: r for r in content["assertionEvidence"]}
        content["assertionEvidence"] = [
            dict(evidence_row(a, []), status="excluded" if a.get("exclusionReason") else "pending")
            if a["pointId"] in self.pending
            else evidence[a["id"]]
            for a in self.assertions
        ]
