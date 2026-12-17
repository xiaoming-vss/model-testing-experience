"""Offline evidence checks for MTX functional candidates. Run with control-plane Python."""

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps/control-plane/src"))

from testing_agent.core.errors import AppError
from testing_agent.domain.acceptance_evidence import validate_evidence
from testing_agent.domain.requirement_artifacts import validate_artifact
from testing_agent.domain.test_scope_analysis import validate_test_scope
from testing_agent.domain.traceable_test_points import validate_traceable_test_points
from testing_agent.services.generation_artifact_validation import strict_json_object


def load(path: Path):
    result = strict_json_object(path.read_text(encoding="utf-8"))
    if "code" in result:
        if result["code"] != 0:
            raise ValueError("unsuccessful response")
        return strict_json_object(result["data"]["content"])
    return result


def normalize(text: str):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


def tally(values):
    counts = Counter(values)
    return {
        "total": counts.total(),
        "unique": len(counts),
        "duplicates": counts.total() - len(counts),
    }


def coverage(known, seen):
    expected = set(known)
    used = set(seen)
    if used - expected:
        raise ValueError("unknown references")
    return {
        "linked": len(used),
        "total": len(expected),
        "missing": sorted(expected - used),
    }


def index(rows):
    by_id = {row["id"]: row for row in rows}
    if len(by_id) != len(rows):
        raise ValueError("duplicate identifiers")
    return by_id


def diff(before, after):
    left, right = index(before), index(after)
    return {
        "added": sorted(right.keys() - left.keys()),
        "removed": sorted(left.keys() - right.keys()),
        "changed": sorted(k for k in left.keys() & right.keys() if left[k] != right[k]),
    }


def assess(material, scope, artifact, *, parent=None, cases=None):
    validate_artifact(material, "document_extraction")
    validate_test_scope(scope, material)
    validate_traceable_test_points(artifact, material, scope)
    points = artifact["testPoints"]
    if not points:
        raise ValueError("empty points")
    ids = index(points)
    criteria = artifact.get("acceptanceCriteria", [])
    active = [c for c in criteria if "exclusionReason" not in c]
    result = {
        "inputsSha256": hashlib.sha256(
            json.dumps(
                [material, scope],
                sort_keys=True,
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode()
        ).hexdigest(),
        "points": tally(normalize(p["name"]) for p in points),
        "modules": len({p["module"] for p in points}),
        "basis": dict(Counter(p["basis"] for p in points)),
        "criteria": tally(
            tuple(normalize(c[k]) for k in ("context", "action", "expected"))
            for c in active
        ),
        "excludedCriteria": len(criteria) - len(active),
        "pointsWithCriteria": coverage(
            ids, (key for c in active for key in c["pointIds"])
        ),
        "reviewStatus": artifact["reviewStatus"],
        "reviewIssues": len(artifact.get("reviewIssues", [])),
        "coverageGaps": len(artifact["coverageGaps"]),
    }
    for group, field in (
        ("testObjects", "testObjectIds"),
        ("impactAreas", "impactAreaIds"),
        ("risks", "riskIds"),
    ):
        result[group] = coverage(
            index(scope[group]), (key for p in points for key in p[field])
        )
    if parent is not None:
        validate_traceable_test_points(parent, material, scope)
        result["revision"] = {
            k: diff(parent.get(k, []), artifact.get(k, []))
            for k in ("testPoints", "acceptanceCriteria")
        }
    if cases is not None:
        if cases.get("historicalCaseFindings"):
            raise ValueError("requires platform historical verification")
        rows = cases["cases"]
        seen = set()
        linked = set()
        for row in rows:
            cid = row["case_id"]
            if not cid or cid in seen:
                raise ValueError("invalid case id")
            seen.add(cid)
            steps, expected = row["test_steps"], row["expected_results"]
            if (
                not isinstance(steps, list)
                or not isinstance(expected, list)
                or not steps
                or len(steps) != len(expected)
                or not all(isinstance(s, str) and s.strip() for s in steps + expected)
            ):
                raise ValueError("invalid step alignment")
            refs = {
                r["pointId"] for r in row["sourcePoints"] if r["stage"] == "case_names"
            }
            if not refs:
                raise ValueError("missing point link")
            linked.update(refs)
        if not rows:
            raise ValueError("empty cases")
        if criteria or "acceptanceEvidence" in cases:
            validate_evidence(cases, criteria)
        result["cases"] = {
            "count": len(rows),
            "points": coverage(ids, linked),
            "evidence": dict(
                Counter(row["status"] for row in cases.get("acceptanceEvidence", []))
            ),
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("material", "scope", "points", "parent", "cases"):
        parser.add_argument(
            "--" + name, type=Path, required=name not in ("parent", "cases")
        )
    args = parser.parse_args()
    try:
        result = assess(
            load(args.material),
            load(args.scope),
            load(args.points),
            parent=load(args.parent) if args.parent else None,
            cases=load(args.cases) if args.cases else None,
        )
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        RecursionError,
        OSError,
        AppError,
    ) as exc:
        print(
            json.dumps(
                {
                    "error": "invalid or unsupported candidate inputs",
                    "category": type(exc).__name__,
                }
            )
        )
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
