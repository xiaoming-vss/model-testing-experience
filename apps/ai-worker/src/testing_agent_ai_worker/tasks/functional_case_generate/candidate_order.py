"""Rank eligible frozen cases by executable evidence, independent of model or array order."""

import re
from collections.abc import Callable


def _pairs(text: str) -> set[str]:
    words = re.findall(r"\w+", text.casefold())
    return {word[i : i + 2] for word in words for i in range(max(len(word) - 1, 1))}


def candidate_ranker(candidates: dict[str, dict]) -> Callable[[str], list[str]]:
    """Build an index once for one frozen pool; never share across revisions or tasks."""
    indexed = {}
    for key, case in candidates.items():
        actions = [step["action"] for step in case["steps"]]
        expected = " ".join(step["expected"] for step in case["steps"])
        evidence = _pairs(" ".join(actions) + " " + expected)
        indexed[key] = evidence, _pairs(case["title"]), case["caseId"]

    def rank(target: str) -> list[str]:
        goal = target.split("】")[-1]
        terms = _pairs(goal)

        def score(key: str) -> tuple:
            evidence, title, case_id = indexed[key]
            return -len(terms & evidence), -len(terms & title), case_id

        return sorted(indexed, key=score)

    return rank


def rank_candidates(target: str, candidates: dict[str, dict]) -> list[str]:
    """Rank a single ad hoc repair pool. Selection still requires independent proof."""
    return candidate_ranker(candidates)(target)
