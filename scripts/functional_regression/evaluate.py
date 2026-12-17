"""Compare completed trial artifacts. Retrieval scores flag cases for human inspection only."""

import argparse
import hashlib
import itertools
import json
import math
import os
import re
from collections import Counter
from pathlib import Path

from .suite import load_suite, sha


def plain(value: str) -> str:
    return " ".join(re.sub(r"^\s*\d+[.、]\s+", "", value).split())


def paths(result: dict) -> dict:
    """Read effective paths once. Never give coverage credit for invalidated cases."""
    items = {}
    for row in result["cases"]:
        if row["case_id"] in items:
            raise ValueError("Duplicate generated case ID")
        items[row["case_id"]] = {
            "mode": "new",
            "title": row["case_title"],
            "pre": list(map(plain, row["precondition"])),
            "steps": [
                (plain(a), plain(b))
                for a, b in zip(row["test_steps"], row["expected_results"], strict=True)
            ],
            "refs": row.get("sourcePoints", []),
        }
    for row in result.get("historicalCaseFindings", []):
        if row["decision"] not in ("modify", "reuse"):
            continue
        body = row["draft"] if row["decision"] == "modify" else row["original"]
        if row["caseId"] in items:
            raise ValueError("Duplicate executable case ID")
        items[row["caseId"]] = {
            "mode": row["decision"],
            "title": body["title"],
            "pre": [
                plain(v if isinstance(v, str) else v["text"])
                for v in body["preconditions"]
            ],
            "steps": [
                (plain(step["action"]), plain(step["expected"]))
                for step in body["steps"]
            ],
            "refs": row["pointRefs"],
        }
    return items


def tokens(text: str) -> set[str]:
    words = re.findall(r"[\u4e00-\u9fff]+|[a-zA-Z0-9_.]+|[><≤≥=]+", text.casefold())
    return {
        piece
        for word in words
        for piece in (
            [word]
            if word.isascii() or len(word) < 3
            else [word[i : i + 2] for i in range(len(word) - 1)]
        )
    }


def describe(path: dict) -> str:
    return " ".join(
        [
            path["title"].split("】")[-1],
            *path["pre"],
            *(a + " " + e for a, e in path["steps"]),
        ]
    )


def search(items: dict, baseline: dict) -> tuple[list, dict]:
    """Exact checks include all preconditions and action/result pairs. Near pairs are suggestions."""
    labels = list(items)
    bodies = {i: tokens(describe(p)) for i, p in items.items()}
    titles = {i: tokens(p["title"].split("】")[-1]) for i, p in items.items()}
    freq = Counter(t for terms in bodies.values() for t in terms)
    w = {t: 1 + math.log((len(items) + 1) / (n + 1)) for t, n in freq.items()}

    def compare(a, b):
        return sum(w.get(t, 1) for t in a & b) / max(1, sum(w.get(t, 1) for t in a | b))

    pairs = []
    for a, b in itertools.combinations(labels, 2):
        same = all(items[a][k] == items[b][k] for k in ("pre", "steps"))
        title = plain(items[a]["title"]) == plain(items[b]["title"])
        body = compare(bodies[a], bodies[b])
        score = 0.7 * body + 0.3 * compare(titles[a], titles[b])
        if same or title or score >= 0.50:
            pairs.append(
                {
                    "left": a,
                    "right": b,
                    "exact": same,
                    "title": title,
                    "score": round(score, 4),
                }
            )
    matches = {}
    for key, name in baseline.items():
        query = tokens(name.split("】")[-1])
        scores = [
            (0.6 * compare(query, titles[i]) + 0.4 * compare(query, bodies[i]), i)
            for i in labels
        ]
        matches[key] = [(i, round(v, 4)) for v, i in sorted(scores, reverse=True)[:5]]
    return sorted(
        pairs, key=lambda p: (p["exact"], p["title"], p["score"]), reverse=True
    ), matches


def measure(folder: Path, spec: dict, baseline: dict) -> dict:
    log = folder / "events.jsonl"
    events = (
        [json.loads(line) for line in log.read_text().splitlines()]
        if log.exists()
        else []
    )
    begins = [e for e in events if e["event"] == "begin"]
    if any(e["source"] != spec["sha256"] for e in begins):
        raise ValueError("Trial input mismatch")
    out = {
        "name": folder.name,
        "calls": sum(e["event"] == "start" for e in events),
        "errors": sum(e["event"] == "transport" for e in events),
        "stageAttempts": dict(Counter(e["stage"] for e in begins)),
        "splitPlanning": any(e["event"] == "split_planning" for e in events),
        "failures": [e["error"] for e in events if e["event"] == "failure"],
    }
    artifacts = []
    for stage in ("case_names", "detailed_cases"):
        f = folder / (stage + ".json")
        if not f.exists():
            return {**out, "missing": stage}
        data = f.read_bytes()
        if not any(
            e["event"] == "complete"
            and e["stage"] == stage
            and e["digest"] == sha(data)
            for e in events
        ):
            raise ValueError(f"Artifact digest mismatch in {folder.name}")
        artifacts.append(json.loads(data))
        if stage == "case_names":
            out["pointStats"] = {
                "points": len(artifacts[0]["testPoints"]),
                "criteria": len(artifacts[0].get("acceptanceCriteria", [])),
                "flags": artifacts[0].get("reviewIssues", []),
            }
    points, result = artifacts
    items = paths(result)
    decisions = {
        f["caseId"]: f["decision"] for f in result.get("historicalCaseFindings", [])
    }
    ids = {p["id"] for p in points["testPoints"]}
    linked = {
        r["pointId"]
        for c in items.values()
        for r in c["refs"]
        if r["stage"] == "case_names"
    }
    pairs, matches = search(items, baseline)
    issues = result.get("reviewIssues", [])
    evidence = result.get("acceptanceEvidence", [])
    return dict(
        **out,
        points=len(ids),
        executable=len(items),
        new=len(result["cases"]),
        counts=dict(Counter(decisions.values())),
        decisions=decisions,
        unlinked=sorted(ids - linked),
        criterion=dict(Counter(r["status"] for r in evidence)),
        pending=[
            r["id"] for r in evidence if r["status"] in ("pending", "needs_review")
        ],
        flags=issues,
        pointFlags=points.get("reviewIssues", []),
        pointGaps=points.get("coverageGaps", []),
        repairs=result.get("coverageChecks", []),
        duplicatePairs=pairs,
        nearest=matches,
        exactPaths=[
            hashlib.sha256(
                json.dumps([c["pre"], c["steps"]], ensure_ascii=False).encode()
            ).hexdigest()
            for c in items.values()
        ],
    )


def reuse_stability(rows: list[dict]) -> dict:
    """Report exact shared identities among completed trials and label the denominator."""
    completed = [r for r in rows if not r.get("missing")]
    result = {"observations": len(completed)}
    if len(completed) < 2:
        return result
    sets = [{k for k, v in r["decisions"].items() if v == "reuse"} for r in completed]
    common, union = len(set.intersection(*sets)), len(set.union(*sets))
    return {
        **result,
        "common": common,
        "union": union,
        "jaccard": common / union if union else None,
    }


def summarize(rows: list[dict]) -> dict:
    complete = [r for r in rows if not r.get("missing")]
    if len(complete) != len(rows):
        return {"complete": len(complete)}

    def common(field):
        sets = [set(r[field]) for r in complete]
        return len(set.intersection(*sets)), len(set.union(*sets))

    changed = {
        k: [r["decisions"].get(k) for r in complete]
        for k in sorted(set().union(*(set(r["decisions"]) for r in complete)))
    }
    return {
        "complete": len(rows),
        "commonPaths": common("exactPaths"),
        "commonReferences": common("decisions"),
        "changed": {k: v for k, v in changed.items() if len(set(v)) > 1},
    }


def evaluate(inputs: Path, results: Path) -> dict:
    spec = load_suite(inputs)
    out = {}
    for key, sample in spec["samples"].items():
        refs = json.loads((inputs / key / "reference.json").read_text())["points"][
            "testPoints"
        ]
        rows = [
            measure(results / f"{key}-{i}", sample, {p["id"]: p["name"] for p in refs})
            for i in range(1, spec["repetitions"] + 1)
        ]
        out[key] = {
            "rows": rows,
            "summary": summarize(rows),
            "reuseStability": reuse_stability(rows),
        }
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("inputs", type=Path)
    parser.add_argument("results", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    scores = evaluate(args.inputs, args.results)
    args.output.write_text(json.dumps(scores, ensure_ascii=False, indent=2))
    print({k: g["summary"]["complete"] for k, g in scores.items()})
