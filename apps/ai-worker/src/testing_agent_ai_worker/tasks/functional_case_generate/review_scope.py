"""Target only changed points and outstanding omissions during the second pass."""


def revision_scope(previous: dict, candidate: dict, issues: list[dict]) -> dict:
    before = {p["id"]: p for p in previous["testPoints"]}
    after = {p["id"]: p for p in candidate["testPoints"]}
    changed = [p for key, p in after.items() if p != before.get(key)]
    return {
        "changed": before != after,
        "testPoints": changed,
        "missing": [i for i in issues if i["targetType"] == "missing"],
    }
