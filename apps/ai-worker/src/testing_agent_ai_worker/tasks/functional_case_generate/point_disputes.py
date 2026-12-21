"""Keep unresolved point identities outside the executable candidate and its evidence."""

import re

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
        self.goals = artifact.get("acceptanceCriteria", [])
        self.pending = pending

    def _record(self, ids: set[str], reason: str, origin: str) -> bool:
        if not ids or not ids <= self.points.keys() or not reason.strip():
            return False
        if any(self.points[k].get("confirmedCriteria", {}).get("expectedResult") for k in ids):
            return False
        for pid in sorted(ids):
            self.pending[pid] = dict(
                pointId=pid,
                name=self.points[pid]["name"],
                reason=reason,
                origin=origin,
                criterionIds=[
                    g["id"]
                    for g in self.goals
                    if "exclusionReason" not in g and g.get("pointIds", [])[:1] == [pid]
                ],
            )
        return True

    @staticmethod
    def locate(batch: dict, reason: str) -> set[str]:
        refs = {p["id"] for p in batch["payload"]["testPoints"]}
        # Read the declared scope before the explanation, which can mention
        # unrelated points for comparison. Accept an exact criterion owner too.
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
            ids = {
                g["pointIds"][0]
                for t in batch["targets"]
                for g in t.get("criteria", [])
                if g["pointIds"] and g["pointIds"][0] in refs and mentioned(g["id"], body)
            }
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
            titles = [self.points[r["pointId"]]["name"] for r in active]
            criteria = [
                g for g in target.get("criteria", []) if g["pointIds"][0] not in self.pending
            ]
            kept.append(dict(target, title="；".join(titles), pointRefs=active, criteria=criteria))
        return scoped_batch(batch, kept)

    def active(self, artifact: dict) -> dict:
        points = [p for p in artifact["testPoints"] if p["id"] not in self.pending]
        if not points:
            raise OutputValidationError("全部测试点均需确认，请先补充业务依据")
        return dict(
            artifact,
            testPoints=points,
            acceptanceCriteria=[
                g
                for g in artifact.get("acceptanceCriteria", [])
                if not g.get("pointIds")
                or g["pointIds"][0] not in self.pending
                or "exclusionReason" in g
            ],
        )

    def attach(self, content: dict) -> None:
        if not self.pending:
            return
        covered = {pid for c in content["cases"] for pid in _ids(c.get("sourcePoints", []))}
        for f in content.get("historicalCaseFindings", []):
            covered.update(_ids(f["pointRefs"]))
        if covered.intersection(self.pending) or not covered:
            raise OutputValidationError("待确认测试点不能计入可执行覆盖")
        content["pendingTestPoints"] = [self.pending[k] for k in self.points if k in self.pending]
        if self.goals:
            evidence = {row["id"]: row for row in content.get("acceptanceEvidence", [])}
            content["acceptanceEvidence"] = [
                dict(g, status="pending", evidence=[])
                if "exclusionReason" not in g
                and g.get("pointIds")
                and g["pointIds"][0] in self.pending
                else evidence[g["id"]]
                for g in self.goals
            ]
