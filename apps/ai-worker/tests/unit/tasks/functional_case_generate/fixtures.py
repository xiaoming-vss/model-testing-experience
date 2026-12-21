def analysis():
    return {
        "schemaVersion": "2.0",
        "artifactType": "test_scope_impact_risk",
        "testObjects": [],
        "impactAreas": [],
        "risks": [],
        "openQuestions": [],
        "nonTestableBlocks": [{"blockId": "B1", "reason": "背景"}],
    }


def case(title="验证登录", module="登录"):
    return {
        "case_module": module,
        "case_title": title,
        "case_type": "功能测试",
        "priority": "2",
        "precondition": [],
        "test_steps": ["1. 登录"],
        "expected_results": ["1. 展示首页"],
    }


def material():
    return {
        "artifactType": "readable_requirement_material",
        "schemaVersion": "0.2",
        "materialBlocks": [{"id": "B1"}],
        "questions": [],
    }


def traceable_points():
    return {
        "schemaVersion": "2.0",
        "artifactType": "traceable_test_points",
        "reviewStatus": "self_review_only",
        "testPoints": [
            {
                "id": "P1",
                "module": "登录",
                "dimension": "功能场景",
                "title": "验证登录",
                "entry": "登录",
                "precondition": "未登录",
                "assertions": [dict(id="P1.a1", check="展示首页", materialBlockIds=["B1"])],
                "basis": "direct",
                "materialBlockIds": ["B1"],
                "testObjectIds": [],
                "impactAreaIds": [],
                "riskIds": [],
                "materialQuestionIds": [],
                "scopeQuestionIds": [],
            }
        ],
    }


def traceable_modules(*modules):
    value = traceable_points()
    template = value["testPoints"][0]
    value["testPoints"] = [
        {
            **template,
            "id": f"P{index}",
            "module": module,
            "title": f"验证{module}登录",
            "assertions": [dict(template["assertions"][0], id=f"P{index}.a1")],
        }
        for index, module in enumerate(modules, 1)
    ]
    return value


def excluded_points(*modules):
    value = traceable_modules(*modules)
    for p in value["testPoints"]:
        p["assertions"][0]["exclusionReason"] = "本次不测"
    return value


def verified_review(prompt, issues=None):
    import json

    data = json.JSONDecoder().raw_decode(prompt[prompt.index('{"material":') :])[0]
    result = {"issues": issues or []}
    if data["reviewScope"] != "global":
        result.update(
            verifiedAssertions=[k for c in data["cases"] for k in c["assertionSteps"]],
            triggerSteps=[1] * len(data["cases"]),
        )
    return json.dumps(result)
