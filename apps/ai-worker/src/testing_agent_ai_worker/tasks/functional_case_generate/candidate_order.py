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
        indexed[key] = actions, expected, evidence, _pairs(case["title"]), case["caseId"]

    def rank(target: str) -> list[str]:
        goal = target.split("】")[-1]
        quoted = set(re.findall(r'[“「"]([^”」"]+)[”」"]', goal))
        operations = [
            re.compile(r"(?<![不未])" + op + r'[“「"]?' + re.escape(label))
            for op, label in re.findall(
                r'(开启|关闭|启用|禁用|点击|单击)[“「"]([^”」"]+)[”」"]', goal
            )
        ]
        terms = _pairs(goal)

        def score(key: str) -> tuple:
            actions, expected, evidence, title, case_id = indexed[key]
            explicit = sum(any(pattern.search(text) for text in actions) for pattern in operations)
            return (
                -explicit,
                -sum(label in expected for label in quoted),
                -len(terms & evidence),
                -len(terms & title),
                len(actions),
                case_id,
            )

        return sorted(indexed, key=score)

    return rank


def rank_candidates(target: str, candidates: dict[str, dict]) -> list[str]:
    """Rank a single ad hoc repair pool. Selection still requires independent proof."""
    return candidate_ranker(candidates)(target)
