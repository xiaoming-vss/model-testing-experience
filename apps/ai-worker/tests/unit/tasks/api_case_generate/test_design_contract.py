import unittest

from testing_agent_ai_worker.tasks.api_case_generate.design_contract import (
    DESIGN_SCHEMA_VERSION,
    DesignValidationError,
    apply_patch_ops,
    request_coverage,
    validate_design_object,
)
from testing_agent_ai_worker.tasks.api_case_generate.generation_contract import (
    GenerationAlignmentError,
    validate_generated_cases_object,
)


def extraction() -> dict:
    return {
        "create_user": {
            "path": "/api/users",
            "method": "POST",
            "headers": {
                "Authorization": "Bearer {{access_token}} # [必传]",
            },
            "query": {"verbose": "boolean (可选) # 是否返回详情"},
            "json": {
                "name": "string (必传, maxLength:20) # 用户名",
                "password": "string (必传, minLength:8) # 密码",
                "age": "integer (可选, minimum:18, maximum:60) # 年龄",
                "role": "string (可选, enum:admin,user) # 角色",
                "email": "string (可选, format:email) # 邮箱",
            },
            "response": {
                "id": "string (format:uuid) # [关键提取] 用户 ID",
                "status": "string # 状态",
            },
        }
    }


def positive_case(case_id: str, title: str, *, patch: dict | None = None) -> dict:
    return {
        "id": case_id,
        "title": title,
        "category": "positive",
        "priority": "P0",
        "intent": title,
        "basis": {"kind": "positive", "section": "", "field": "", "constraint": ""},
        "patch": patch or {},
        "expected": {
            "statusClass": "2xx",
            "assertions": [
                {
                    "assertSource": "body_jsonpath",
                    "targetExpr": "$.id",
                    "comparator": "exists",
                    "expectedValue": "",
                }
            ]
            if case_id == "create_user_positive_full"
            else [],
        },
    }


def negative_case(
    case_id: str,
    title: str,
    *,
    kind: str,
    section: str,
    field: str,
    constraint: str,
    patch: dict,
) -> dict:
    return {
        "id": case_id,
        "title": title,
        "category": "negative",
        "priority": "P1",
        "intent": title,
        "basis": {
            "kind": kind,
            "section": section,
            "field": field,
            "constraint": constraint,
        },
        "patch": patch,
        "expected": {"statusClass": "4xx", "assertions": []},
    }


def missing_case(name: str, section: str, field: str) -> dict:
    return negative_case(
        f"{name}_{section}_missing_{field}",
        f"{name}-缺少{section}/{field}",
        kind="required",
        section=section,
        field=f"/{field}",
        constraint="required",
        patch={section: [{"op": "remove", "path": f"/{field}"}]},
    )


def tasks_detail() -> tuple[dict, dict]:
    baseline = {
        "method": "GET",
        "path": "/tasks/{id}",
        "path_params": {"id": "integer (必传) # 任务 ID"},
        "headers": {"Authorization": "Bearer {{access_token}} # [必传]"},
    }
    cases = [
        positive_case("tasks_detail_full", "查询任务-正向-全参数"),
        missing_case("tasks_detail", "headers", "Authorization"),
        negative_case(
            "tasks_detail_invalid_id",
            "查询任务-反向-ID类型非法",
            kind="type",
            section="path_params",
            field="/id",
            constraint="integer",
            patch={"path_params": [{"op": "replace", "path": "/id", "value": "invalid"}]},
        ),
    ]
    return baseline, {
        "method": baseline["method"],
        "path": baseline["path"],
        "cases": cases,
        "uncovered": [],
    }


def boundary_case(
    case_id: str,
    title: str,
    *,
    value: int,
    status_class: str,
    constraint: str = "minimum:18",
) -> dict:
    return {
        "id": case_id,
        "title": title,
        "category": "boundary",
        "priority": "P1",
        "intent": title,
        "basis": {
            "kind": "constraint",
            "section": "json",
            "field": "/age",
            "constraint": constraint,
        },
        "patch": {"json": [{"op": "replace", "path": "/age", "value": value}]},
        "expected": {"statusClass": status_class, "assertions": []},
    }


def design() -> dict:
    return {
        "schemaVersion": DESIGN_SCHEMA_VERSION,
        "interfaces": {
            "create_user": {
                "method": "POST",
                "path": "/api/users",
                "cases": [
                    positive_case("create_user_positive_full", "创建用户-正向-全参数"),
                    positive_case(
                        "create_user_positive_minimal",
                        "创建用户-正向-仅必填",
                        patch={
                            "query": [{"op": "remove", "path": "/verbose"}],
                            "json": [
                                {"op": "remove", "path": "/age"},
                                {"op": "remove", "path": "/role"},
                                {"op": "remove", "path": "/email"},
                            ],
                        },
                    ),
                    negative_case(
                        "create_user_missing_password",
                        "创建用户-反向-缺少必填密码",
                        kind="required",
                        section="json",
                        field="/password",
                        constraint="required",
                        patch={"json": [{"op": "remove", "path": "/password"}]},
                    ),
                    negative_case(
                        "create_user_missing_name",
                        "创建用户-反向-缺少必填用户名",
                        kind="required",
                        section="json",
                        field="/name",
                        constraint="required",
                        patch={"json": [{"op": "remove", "path": "/name"}]},
                    ),
                    negative_case(
                        "create_user_missing_authorization",
                        "创建用户-反向-缺少认证头",
                        kind="required",
                        section="headers",
                        field="/Authorization",
                        constraint="required",
                        patch={"headers": [{"op": "remove", "path": "/Authorization"}]},
                    ),
                    negative_case(
                        "create_user_age_wrong_type",
                        "创建用户-反向-年龄类型非法",
                        kind="type",
                        section="json",
                        field="/age",
                        constraint="integer",
                        patch={"json": [{"op": "replace", "path": "/age", "value": "old"}]},
                    ),
                    negative_case(
                        "create_user_role_invalid_enum",
                        "创建用户-反向-角色枚举非法",
                        kind="constraint",
                        section="json",
                        field="/role",
                        constraint="enum:admin,user",
                        patch={"json": [{"op": "replace", "path": "/role", "value": "guest"}]},
                    ),
                    boundary_case(
                        "create_user_age_at_minimum",
                        "创建用户-边界-年龄等于最小值",
                        value=18,
                        status_class="2xx",
                    ),
                    boundary_case(
                        "create_user_age_below_minimum",
                        "创建用户-边界-年龄低于最小值",
                        value=17,
                        status_class="4xx",
                    ),
                    negative_case(
                        "create_user_email_invalid_format",
                        "创建用户-反向-邮箱格式非法",
                        kind="constraint",
                        section="json",
                        field="/email",
                        constraint="format:email",
                        patch={
                            "json": [{"op": "replace", "path": "/email", "value": "not-an-email"}]
                        },
                    ),
                ],
                "uncovered": [],
            }
        },
    }


def yaml_case(
    order: int,
    design_case: dict,
    *,
    body: dict,
    headers: dict | None = None,
    assertions: list[dict] | None = None,
) -> dict:
    status_class = design_case["expected"]["statusClass"]
    rules = [
        {
            "name": "状态码下界",
            "enabled": True,
            "orderNo": 1,
            "assertSource": "status_code",
            "targetExpr": "",
            "comparator": "gte",
            "expectedValue": "200" if status_class == "2xx" else "400",
        },
        {
            "name": "状态码上界",
            "enabled": True,
            "orderNo": 2,
            "assertSource": "status_code",
            "targetExpr": "",
            "comparator": "lt",
            "expectedValue": "300" if status_class == "2xx" else "500",
        },
    ]
    for index, item in enumerate(assertions or [], start=3):
        rules.append({"name": f"业务断言{index}", "enabled": True, "orderNo": index, **item})
    return {
        "name": design_case["title"],
        "description": design_case["intent"],
        "enabled": True,
        "orderNo": order,
        "method": "POST",
        "urlTemplate": "/api/users",
        "headers": headers if headers is not None else {"Authorization": "Bearer {{access_token}}"},
        "bodyType": "json",
        "bodyJson": body,
        "timeoutMs": 5000,
        "continueOnFailure": False,
        "extractRules": [],
        "assertRules": rules,
    }


def generated_cases() -> dict:
    rows = design()["interfaces"]["create_user"]["cases"]
    full = {
        "name": "张三",
        "password": "password1",
        "age": 30,
        "role": "admin",
        "email": "a@example.com",
    }
    minimal = {"name": "张三", "password": "password1"}
    missing_password = {"name": "张三", "age": 30, "role": "admin", "email": "a@example.com"}
    missing_name = {"password": "password1", "age": 30, "role": "admin", "email": "a@example.com"}
    wrong_type = {
        "name": "张三",
        "password": "password1",
        "age": "old",
        "role": "admin",
        "email": "a@example.com",
    }
    invalid_enum = {
        "name": "张三",
        "password": "password1",
        "age": 30,
        "role": "guest",
        "email": "a@example.com",
    }
    at_minimum = {
        "name": "张三",
        "password": "password1",
        "age": 18,
        "role": "admin",
        "email": "a@example.com",
    }
    below_minimum = {
        "name": "张三",
        "password": "password1",
        "age": 17,
        "role": "admin",
        "email": "a@example.com",
    }
    invalid_format = {
        "name": "张三",
        "password": "password1",
        "age": 30,
        "role": "admin",
        "email": "not-an-email",
    }
    bodies = [
        full,
        minimal,
        missing_password,
        missing_name,
        full,
        wrong_type,
        invalid_enum,
        at_minimum,
        below_minimum,
        invalid_format,
    ]
    assertion = [
        {
            "assertSource": "body_jsonpath",
            "targetExpr": "$.id",
            "comparator": "exists",
            "expectedValue": "",
        }
    ]
    cases = []
    for index, (row, body) in enumerate(zip(rows, bodies, strict=True), start=1):
        cases.append(
            yaml_case(
                index,
                row,
                body=body,
                headers={} if row["id"].endswith("missing_authorization") else None,
                assertions=assertion if row["id"].endswith("positive_full") else None,
            )
        )
    return {"cases": cases}


class DesignContractTests(unittest.TestCase):
    def test_bad_array_indices_are_path_aware_design_errors(self) -> None:
        baseline = {"json": {"items": [{"value": "string (可选)"}]}}
        for token in ("²", "9" * 5_000):
            for op in ("add", "replace", "remove"):
                with self.subTest(op=op, token_length=len(token)):
                    patch = {"op": op, "path": f"/items/{token}"}
                    if op != "remove":
                        patch["value"] = {}
                    with self.assertRaisesRegex(
                        DesignValidationError, r"probe\[0\]\.path: .*数组索引"
                    ):
                        apply_patch_ops(baseline, "json", [patch], "probe")
        with self.assertRaisesRegex(DesignValidationError, r"probe\[0\]\.path: 补丁父容器不存在"):
            apply_patch_ops(baseline, "json", [{"op": "remove", "path": "/items/²/value"}], "probe")
        for token in ("00", "٠"):
            patched, _ = apply_patch_ops(
                baseline, "json", [{"op": "remove", "path": f"/items/{token}"}], "probe"
            )
            self.assertEqual(patched, {"items": []})

        original = extraction()
        original["create_user"]["json"]["items"] = ["string (可选)"]
        payload = design()
        payload["interfaces"]["create_user"]["uncovered"] = [
            {
                "kind": "type",
                "section": "json",
                "field": "/items/²",
                "constraint": "string",
                "reason": "soft_cap",
            }
        ]
        for collect in (False, True):
            with self.assertRaisesRegex(
                DesignValidationError, r"uncovered\[0\].*在提取产物中不存在"
            ):
                validate_design_object(payload, original, collect_issues=collect)

    def test_invalid_boundary_does_not_hide_unpaired_boundary_for_another_field(self) -> None:
        baseline = extraction()
        baseline["create_user"]["json"]["score"] = "integer (可选, minimum:18)"
        payload = design()
        cases = payload["interfaces"]["create_user"]["cases"]
        invalid_age = next(case for case in cases if case["id"] == "create_user_age_below_minimum")
        invalid_age["intent"] = []
        score = boundary_case("score_minimum", "分数边界", value=18, status_class="2xx")
        score["basis"]["field"] = "/score"
        score["patch"]["json"][0]["path"] = "/score"
        cases.append(score)
        with self.assertRaises(DesignValidationError) as caught:
            validate_design_object(payload, baseline, collect_issues=True)
        self.assertIn(".intent", str(caught.exception))
        self.assertIn("缺少成对用例：json/score", str(caught.exception))
        self.assertNotIn("json/age", str(caught.exception))

    def test_request_coverage_lists_only_resolvable_removals(self) -> None:
        nested = {
            "path_params": {"id": "string (必传)"},
            "json": {
                "": {"hidden": "string (可选)"},
                "n/est": [{"a~b": "string (必传)", "note": "string (可选)", "": "string (必传)"}],
            },
        }
        hints = request_coverage(nested)
        self.assertEqual(
            hints,
            {
                "required": [{"section": "json", "field": "/n~1est/0/a~0b"}],
                "optional": [{"section": "json", "field": "/n~1est/0/note"}],
            },
        )
        for refs in hints.values():
            for ref in refs:
                _, applied = apply_patch_ops(
                    nested, ref["section"], [{"op": "remove", "path": ref["field"]}], "probe"
                )
                self.assertTrue(applied)
        for body in ("opaque raw body", "string (必传)"):
            self.assertEqual(request_coverage({"data": body}), {"required": [], "optional": []})

    def test_invalid_enum_values_raise_design_errors_at_the_field(self) -> None:
        mutations = (
            (("category",), "cases[0].category"),
            (("priority",), "cases[0].priority"),
            (("basis", "kind"), "cases[0].basis.kind"),
            (("expected", "statusClass"), "cases[0].expected.statusClass"),
            (
                ("expected", "assertions", 0, "assertSource"),
                "cases[0].expected.assertions[0].assertSource",
            ),
            (
                ("expected", "assertions", 0, "comparator"),
                "cases[0].expected.assertions[0].comparator",
            ),
            (("patch", "query", 0, "op"), "cases[1].patch.query[0].op"),
        )
        for locator, message in mutations:
            with self.subTest(field=message):
                payload = design()
                index = 1 if locator[0] == "patch" else 0
                node = payload["interfaces"]["create_user"]["cases"][index]
                if locator[:2] == ("expected", "assertions"):
                    node["expected"]["assertions"] = [
                        {
                            "assertSource": "body_jsonpath",
                            "targetExpr": "$.id",
                            "comparator": "exists",
                            "expectedValue": "",
                        }
                    ]
                for step in locator[:-1]:
                    node = node[step]
                node[locator[-1]] = []
                with self.assertRaises(DesignValidationError) as caught:
                    validate_design_object(payload, extraction())
                self.assertIn(message, str(caught.exception))
        for field in ("kind", "reason"):
            with self.subTest(uncovered=field):
                payload = design()
                payload["interfaces"]["create_user"]["uncovered"] = [
                    {
                        "kind": "type",
                        "section": "json",
                        "field": "/name",
                        "constraint": "string",
                        "reason": "soft_cap",
                        field: {},
                    }
                ]
                with self.assertRaises(DesignValidationError) as caught:
                    validate_design_object(payload, extraction())
                self.assertIn(f"uncovered[0].{field}", str(caught.exception))

    def test_required_coverage_feedback_respects_the_three_case_cap(self) -> None:
        baseline, item = tasks_detail()
        baseline["query"] = {"tenant": "string (必传)"}
        baseline["data"] = {"media": "string (必传)", "upload": "string (必传)"}
        item["cases"].pop(1)
        payload = {"schemaVersion": DESIGN_SCHEMA_VERSION, "interfaces": {"tasks_detail": item}}
        extracted = {"tasks_detail": baseline}
        with self.assertRaisesRegex(
            DesignValidationError,
            r"从 data/media, data/upload, headers/Authorization, query/tenant 中选择 1 至 3 项"
            r"设计必填缺失用例，其余写入 uncovered",
        ):
            validate_design_object(payload, extracted)

        item["cases"].append(missing_case("tasks_detail", "headers", "Authorization"))
        with self.assertRaisesRegex(
            DesignValidationError, "uncovered，缺少：data/media, data/upload, query/tenant"
        ):
            validate_design_object(payload, extracted)
        item["uncovered"] = [
            {
                "kind": "required",
                "section": section,
                "field": field,
                "constraint": "required",
                "reason": "soft_cap",
            }
            for section, field in (("data", "/media"), ("data", "/upload"), ("query", "/tenant"))
        ]
        self.assertEqual(validate_design_object(payload, extracted), payload)

    def test_path_is_excluded_from_required_and_optional_removal_coverage(self) -> None:
        for marker in ("必传", "可选"):
            with self.subTest(marker=marker):
                baseline, item = tasks_detail()
                baseline["path_params"]["id"] = f"integer ({marker}) # 任务 ID"
                result = {
                    "schemaVersion": DESIGN_SCHEMA_VERSION,
                    "interfaces": {"tasks_detail": item},
                }
                self.assertEqual(validate_design_object(result, {"tasks_detail": baseline}), result)

                del baseline["headers"]
                del item["cases"][1]
                self.assertEqual(validate_design_object(result, {"tasks_detail": baseline}), result)

    def test_required_coverage_counts_only_removable_fields(self) -> None:
        baseline, item = tasks_detail()
        baseline["query"] = {"tenant": "string (必传)", "verbose": "boolean (可选)"}
        baseline["json"] = {"name": "string (必传)"}
        item["cases"].append(missing_case("tasks_detail", "json", "name"))
        minimal = positive_case(
            "tasks_detail_min",
            "查询任务-正向-最小参数",
            patch={"query": [{"op": "remove", "path": "/verbose"}]},
        )
        item["cases"].append(minimal)
        payload = {"schemaVersion": DESIGN_SCHEMA_VERSION, "interfaces": {"tasks_detail": item}}
        extracted = {"tasks_detail": baseline}

        with self.assertRaisesRegex(DesignValidationError, "缺少必填缺失用例：query/tenant"):
            validate_design_object(payload, extracted)
        item["cases"].append(missing_case("tasks_detail", "query", "tenant"))
        self.assertEqual(validate_design_object(payload, extracted), payload)

        minimal["patch"]["query"].append({"op": "remove", "path": "/tenant"})
        with self.assertRaisesRegex(DesignValidationError, "正向用例不能删除必传字段"):
            validate_design_object(payload, extracted)
        minimal["patch"]["query"].pop()

        baseline["json"]["source"] = "string (必传)"
        with self.assertRaisesRegex(DesignValidationError, "uncovered，缺少：json/source"):
            validate_design_object(payload, extracted)
        item["uncovered"].append(
            {
                "kind": "required",
                "section": "json",
                "field": "/source",
                "constraint": "required",
                "reason": "soft_cap",
            }
        )
        self.assertEqual(validate_design_object(payload, extracted), payload)

        item["uncovered"].clear()
        item["cases"].append(missing_case("tasks_detail", "json", "source"))
        with self.assertRaisesRegex(DesignValidationError, "最多 3 条必填缺失用例"):
            validate_design_object(payload, extracted)

    def test_accepts_valid_design(self) -> None:
        result = validate_design_object(design(), extraction())
        self.assertEqual(len(result["interfaces"]["create_user"]["cases"]), 10)

    def test_rejects_interface_set_mismatch(self) -> None:
        value = design()
        value["interfaces"]["another"] = value["interfaces"].pop("create_user")
        with self.assertRaisesRegex(DesignValidationError, "接口集合"):
            validate_design_object(value, extraction())

    def test_rejects_required_basis_not_in_extraction(self) -> None:
        value = design()
        case = value["interfaces"]["create_user"]["cases"][2]
        case["basis"]["field"] = "/unknown"
        with self.assertRaisesRegex(DesignValidationError, "不存在"):
            validate_design_object(value, extraction())

    def test_rejects_boundary_status_mismatch(self) -> None:
        value = design()
        value["interfaces"]["create_user"]["cases"][7]["expected"]["statusClass"] = "4xx"
        with self.assertRaisesRegex(DesignValidationError, "越界"):
            validate_design_object(value, extraction())

    def test_rejects_short_boundary_pair(self) -> None:
        value = design()
        cases = value["interfaces"]["create_user"]["cases"]
        value["interfaces"]["create_user"]["cases"] = [
            case for case in cases if case["id"] != "create_user_age_below_minimum"
        ]
        with self.assertRaisesRegex(DesignValidationError, "边界约束"):
            validate_design_object(value, extraction())

    def test_rejects_assertion_not_in_response(self) -> None:
        value = design()
        value["interfaces"]["create_user"]["cases"][0]["expected"]["assertions"][0][
            "targetExpr"
        ] = "$.unknown"
        with self.assertRaisesRegex(DesignValidationError, "响应"):
            validate_design_object(value, extraction())

    def test_rejects_duplicate_titles_and_ids(self) -> None:
        value = design()
        first, second = value["interfaces"]["create_user"]["cases"][:2]
        second["title"] = first["title"].upper()
        with self.assertRaisesRegex(DesignValidationError, "title"):
            validate_design_object(value, extraction())

    def test_rejects_patch_remove_missing_target(self) -> None:
        value = design()
        value["interfaces"]["create_user"]["cases"][1]["patch"]["json"].append(
            {"op": "remove", "path": "/unknown"}
        )
        with self.assertRaisesRegex(DesignValidationError, "不存在"):
            validate_design_object(value, extraction())


class GenerationAlignmentTests(unittest.TestCase):
    def test_accepts_aligned_cases(self) -> None:
        cases = validate_generated_cases_object(generated_cases(), extraction(), design())
        self.assertEqual(len(cases.cases), 10)

    def test_rejects_extra_case(self) -> None:
        value = generated_cases()
        value["cases"].append(
            dict(value["cases"][-1], name="额外用例", description="额外", orderNo=11)
        )
        with self.assertRaisesRegex(GenerationAlignmentError, "数量"):
            validate_generated_cases_object(value, extraction(), design())

    def test_rejects_disabled_case_or_assertion(self) -> None:
        value = generated_cases()
        value["cases"][0]["enabled"] = False
        with self.assertRaisesRegex(GenerationAlignmentError, "必须启用"):
            validate_generated_cases_object(value, extraction(), design())

        value = generated_cases()
        value["cases"][0]["assertRules"][0]["enabled"] = False
        with self.assertRaisesRegex(GenerationAlignmentError, "必须启用"):
            validate_generated_cases_object(value, extraction(), design())

    def test_rejects_missing_required_or_extra_body_fields(self) -> None:
        value = generated_cases()
        value["cases"][0]["bodyJson"] = {}
        with self.assertRaisesRegex(GenerationAlignmentError, "缺少必传字段"):
            validate_generated_cases_object(value, extraction(), design())

        value = generated_cases()
        value["cases"][0]["bodyJson"]["admin"] = True
        with self.assertRaisesRegex(GenerationAlignmentError, "基线之外"):
            validate_generated_cases_object(value, extraction(), design())

    def test_rejects_removing_path_parameter(self) -> None:
        extraction_value = extraction()
        extraction_value["create_user"]["path"] = "/api/users/{userId}"
        extraction_value["create_user"]["path_params"] = {"userId": "string (必传) # 用户 ID"}
        value = design()
        value["interfaces"]["create_user"]["path"] = "/api/users/{userId}"
        case = value["interfaces"]["create_user"]["cases"][2]
        case["basis"] = {
            "kind": "required",
            "section": "path_params",
            "field": "/userId",
            "constraint": "required",
        }
        case["patch"] = {"path_params": [{"op": "remove", "path": "/userId"}]}
        with self.assertRaisesRegex(DesignValidationError, "路径参数不能删除"):
            validate_design_object(value, extraction_value)

    def test_rejects_repaired_invalid_value(self) -> None:
        value = generated_cases()
        value["cases"][5]["bodyJson"]["age"] = 20
        with self.assertRaisesRegex(GenerationAlignmentError, "不一致"):
            validate_generated_cases_object(value, extraction(), design())

    def test_rejects_extra_extract_rules(self) -> None:
        value = generated_cases()
        value["cases"][0]["extractRules"] = [
            {
                "name": "提取ID",
                "enabled": True,
                "orderNo": 1,
                "source": "body_jsonpath",
                "sourceExpr": "$.id",
                "varKey": "id",
                "defaultValue": "",
            }
        ]
        with self.assertRaisesRegex(GenerationAlignmentError, "提取规则"):
            validate_generated_cases_object(value, extraction(), design())

    def test_rejects_missing_design_assertion(self) -> None:
        value = generated_cases()
        value["cases"][0]["assertRules"] = value["cases"][0]["assertRules"][:2]
        with self.assertRaisesRegex(GenerationAlignmentError, "业务断言"):
            validate_generated_cases_object(value, extraction(), design())

    def test_accepts_global_order_offset_for_batch(self) -> None:
        batch_design = {
            "schemaVersion": DESIGN_SCHEMA_VERSION,
            "interfaces": {
                "create_user": {
                    "method": "POST",
                    "path": "/api/users",
                    "cases": design()["interfaces"]["create_user"]["cases"][9:],
                    "uncovered": [],
                }
            },
        }
        batch_cases = {"cases": [dict(generated_cases()["cases"][9], orderNo=10)]}
        result = validate_generated_cases_object(
            batch_cases,
            extraction(),
            batch_design,
            start_order_no=10,
        )
        self.assertEqual(result.cases[0].orderNo, 10)


if __name__ == "__main__":
    unittest.main()
