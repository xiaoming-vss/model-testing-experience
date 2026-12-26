import unittest

import yaml

from testing_agent_ai_worker.tasks.ui_case_generate.executor import (
    _validate_ui_stage_yaml,
)

VALID_YAML = """- name: 登录成功
  enabled: true
  stepsJson:
    - orderNo: 1
      stepName: 打开登录页
      keyword: open
      operationValue: /login
      continueOnFailure: false
      enabled: true
    - orderNo: 2
      stepName: 点击登录
      keyword: click
      locatorType: role
      locatorValue: button
      continueOnFailure: false
      enabled: true
  orderNo: 1
"""


ALL_KEYWORDS_YAML = """- name: 所有关键字字段规则
  enabled: true
  stepsJson:
    - {orderNo: 1, stepName: 打开页面, keyword: open, operationValue: /login, continueOnFailure: false, enabled: true}
    - {orderNo: 2, stepName: 刷新页面, keyword: reload, continueOnFailure: false, enabled: true}
    - {orderNo: 3, stepName: 点击元素, keyword: click, locatorType: css, locatorValue: button, continueOnFailure: false, enabled: true}
    - {orderNo: 4, stepName: 双击元素, keyword: dblclick, locatorType: xpath, locatorValue: //button, continueOnFailure: false, enabled: true}
    - {orderNo: 5, stepName: 输入内容, keyword: input, locatorType: placeholder, locatorValue: 用户名, operationValue: tester, continueOnFailure: false, enabled: true}
    - {orderNo: 6, stepName: 清空内容, keyword: clear, locatorType: label, locatorValue: 用户名, continueOnFailure: false, enabled: true}
    - {orderNo: 7, stepName: 按下回车, keyword: press, locatorType: test_id, locatorValue: username, operationValue: Enter, continueOnFailure: false, enabled: true}
    - {orderNo: 8, stepName: 等待文本, keyword: wait_text, locatorType: testid, locatorValue: result, operationValue: 成功, continueOnFailure: false, enabled: true}
    - {orderNo: 9, stepName: 断言文本, keyword: assert_text, locatorType: text, locatorValue: 成功, operationValue: 成功, comparator: contains, continueOnFailure: false, enabled: true}
    - {orderNo: 10, stepName: 断言可见, keyword: assert_visible, locatorType: role, locatorValue: button, operationValue: '3000', continueOnFailure: false, enabled: true}
    - {orderNo: 11, stepName: 断言隐藏, keyword: assert_hidden, locatorType: text, locatorValue: 转换格式必填, operationValue: '3000', continueOnFailure: false, enabled: true}
    - {orderNo: 12, stepName: 断言地址, keyword: assert_url, operationValue: /projects, comparator: eq, continueOnFailure: false, enabled: true}
    - {orderNo: 13, stepName: 截图, keyword: screenshot, continueOnFailure: false, enabled: true}
    - {orderNo: 14, stepName: 固定等待, keyword: sleep, operationValue: '1000', continueOnFailure: false, enabled: true}
  orderNo: 1
"""


class UiCaseExecutorTests(unittest.TestCase):
    def test_rejects_draft_fields_even_on_complete_cases(self):
        case = yaml.safe_load(VALID_YAML)[0]
        for field, target in (("draftVersion", case), ("missingFields", case["stepsJson"][0])):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "不支持的字段"):
                target[field] = []
                _validate_ui_stage_yaml(yaml.safe_dump([case]))
            del target[field]

    def test_validator_rejects_single_mapping(self) -> None:
        with self.assertRaisesRegex(ValueError, "顶层必须是 YAML list"):
            _validate_ui_stage_yaml(VALID_YAML.removeprefix("- ").replace("\n  ", "\n"))

    def test_validator_accepts_multiple_cases_with_empty_steps_and_incrementing_order(self) -> None:
        output = """- name: 登录成功
  enabled: true
  stepsJson: []
  orderNo: 1
- name: 用户名为空登录失败
  enabled: true
  stepsJson: []
  orderNo: 2
"""
        self.assertEqual(2, _validate_ui_stage_yaml(output))

    def test_validator_accepts_all_supported_keyword_contracts(self) -> None:
        self.assertEqual(1, _validate_ui_stage_yaml(ALL_KEYWORDS_YAML))

    def test_validator_rejects_invalid_case_and_step_order(self) -> None:
        with self.assertRaisesRegex(ValueError, "跨用例连续递增"):
            _validate_ui_stage_yaml(VALID_YAML.rsplit("orderNo: 1", 1)[0] + "orderNo: 2\n")
        with self.assertRaisesRegex(ValueError, "从 1 开始连续递增"):
            _validate_ui_stage_yaml(VALID_YAML.replace("- orderNo: 1", "- orderNo: 2", 1))

    def test_validator_rejects_unsupported_keyword_and_locator_type(self) -> None:
        with self.assertRaisesRegex(ValueError, "keyword 不受支持"):
            _validate_ui_stage_yaml(
                ALL_KEYWORDS_YAML.replace("keyword: reload", "keyword: wait_visible")
            )
        with self.assertRaisesRegex(ValueError, "locatorType 不受支持"):
            _validate_ui_stage_yaml(
                ALL_KEYWORDS_YAML.replace("locatorType: css", "locatorType: id", 1)
            )

    def test_validator_enforces_locator_rules(self) -> None:
        with self.assertRaisesRegex(ValueError, "locatorType 不受支持或缺失"):
            _validate_ui_stage_yaml(ALL_KEYWORDS_YAML.replace("locatorType: css, ", "", 1))
        with self.assertRaisesRegex(ValueError, "不应包含 locatorType/locatorValue"):
            _validate_ui_stage_yaml(
                ALL_KEYWORDS_YAML.replace(
                    "keyword: reload, ",
                    "keyword: reload, locatorType: css, locatorValue: body, ",
                    1,
                )
            )

    def test_validator_enforces_operation_value_rules(self) -> None:
        with self.assertRaisesRegex(ValueError, "必须包含 operationValue"):
            _validate_ui_stage_yaml(ALL_KEYWORDS_YAML.replace("operationValue: /login, ", "", 1))
        with self.assertRaisesRegex(ValueError, "不应包含 operationValue"):
            _validate_ui_stage_yaml(
                ALL_KEYWORDS_YAML.replace(
                    "keyword: clear, ", "keyword: clear, operationValue: value, ", 1
                )
            )

    def test_validator_enforces_comparator_rules(self) -> None:
        with self.assertRaisesRegex(ValueError, "comparator 必须是 eq 或 contains"):
            _validate_ui_stage_yaml(
                ALL_KEYWORDS_YAML.replace("comparator: contains", "comparator: ne")
            )
        with self.assertRaisesRegex(ValueError, "不应包含 comparator"):
            _validate_ui_stage_yaml(
                ALL_KEYWORDS_YAML.replace("keyword: click, ", "keyword: click, comparator: eq, ", 1)
            )

    def test_validator_requires_step_default_fields(self) -> None:
        with self.assertRaisesRegex(ValueError, "缺少必填字段"):
            _validate_ui_stage_yaml(VALID_YAML.replace("      continueOnFailure: false\n", "", 1))
        with self.assertRaisesRegex(ValueError, "缺少必填字段"):
            _validate_ui_stage_yaml(VALID_YAML.replace("      enabled: true\n", "", 1))


if __name__ == "__main__":
    unittest.main()
