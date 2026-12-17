"""Compare two redacted, control-plane-validated runs of the same frozen suite."""

import argparse
import json
from collections import Counter
from pathlib import Path

from .suite import MANIFEST


def index(report: dict) -> dict:
    manifest = json.loads(MANIFEST.read_text())
    trials = range(1, manifest["repetitions"] + 1)
    expected = manifest["samples"]
    if report.keys() != expected.keys():
        raise ValueError("Sample keys differ from the frozen manifest")
    result = {}
    for key, rows in report.items():
        if sorted(r["trial"] for r in rows) != list(trials):
            raise ValueError("Trial missing or repeated")
        for row in rows:
            if row["complete"]:
                if set(row["modelChecks"]) != set(expected[key]["focus"]):
                    raise ValueError("Incomplete fixed-target review")
                if [s["stage"] for s in row["stages"] if s["record"] == "ok"] != [
                    "case_names",
                    "detailed_cases",
                ]:
                    raise ValueError("Missing successful stage")
            result[key, row["trial"]] = row
    return result


def totals(rows: list[dict]) -> dict:
    successes = [r for r in rows if r["complete"]]
    failures = [sum(s["record"] != "ok" for s in r["stages"]) for r in successes]
    result = {
        "trials": len(rows),
        "first": failures.count(0),
        "withinOneRestart": sum(v <= 1 for v in failures),
        "completed": len(successes),
    }
    if not successes:
        return result
    checks = Counter(v for r in successes for v in r["modelChecks"].values())
    pairs = Counter()
    for row in successes:
        pairs.update(row["pairReview"])
    executable = sum(r["executable"] for r in successes)
    reused = sum(r["counts"].get("reuse", 0) for r in successes)
    return {
        **result,
        "executable": executable,
        "new": sum(r["new"] for r in successes),
        "modify": sum(r["counts"].get("modify", 0) for r in successes),
        "invalidate": sum(r["counts"].get("invalidate", 0) for r in successes),
        "reuse": reused,
        "reuseRate": reused / executable if executable else None,
        "exactPairs": sum(r["exact"] for r in successes),
        "reviewedPairs": dict(pairs),
        "pending": sum(len(r["pending"]) for r in successes),
        "criteria": sum(r["criteria"] for r in successes),
        "checks": dict(checks),
    }


def compare(before: dict, after: dict) -> dict:
    old, new = index(before), index(after)
    shared = [k for k, r in old.items() if r["complete"] and new[k]["complete"]]
    return {
        "bothComplete": [f"{k}-{i}" for k, i in shared],
        **{
            label: {
                "all": totals(list(data.values())),
                "paired": totals([data[k] for k in shared]),
                "samples": {
                    key: totals([v for (name, _), v in data.items() if name == key])
                    for key in before
                },
            }
            for label, data in (("before", old), ("after", new))
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            compare(
                json.loads(args.before.read_text()), json.loads(args.after.read_text())
            ),
            ensure_ascii=False,
            indent=2,
        )
    )
