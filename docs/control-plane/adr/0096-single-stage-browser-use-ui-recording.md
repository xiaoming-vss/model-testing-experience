# ADR 0096 单阶段 Browser-Use UI 录制生成

- 状态：已接受
- 日期：2026-12-26
- 取代：[ADR 0011](0011-ui-generation-repository-source.md)、[ADR 0040](0040-ui-element-state-inventory.md)、[ADR 0041](0041-source-first-ui-surface-verification.md)、[ADR 0047](0047-ui-surface-element-library-import.md)
- 被取代：—
- 关联：[UI 录制生成](../ui-recorded-generation.md)、[ADR 0094](0094-ui-case-library-and-coverage-bindings.md)、[元素库](../ui-element-library.md)
- 消费方：控制面、AI Worker、Studio、API/UI Worker

## 背景

源码推断的控件可能与运行时 DOM 不一致。旧流程要求先选仓库，再审核控件清单、场景设计和 YAML 草稿。即使测试环境和正式功能用例都已就绪，缺少前端源码也会阻止生成。现场数据与预期不符时，如果录制提前结束，正式用例就无法复现问题。

## 决策

控制面与 Studio 只提供一个 UI 阶段 `ui_yaml`，显示为「UI 录制生成」，快照固定为 `uiWorkflowVersion: "ui_recorded/1.0"`。输入为选定的正式功能用例、测试环境和写入模式。前端源码绑定可选，保留 `source-options`，定位依据取自实时 DOM。

AI Worker 只用 Browser-Use 探索页面，根据实际操作的 DOM 元素合成平台定位器和步骤。通过 `api-ui-worker` 使用 Playwright 独立回放。保留录制技能 `mtx-record-ui-test-case` 的 `SKILL.md` 和 `prompts/repair.md`，根据回放证据修复定位或等待，禁止削弱原断言。

现场数据或断言与预期不符时，保留预期和差异证据，继续探索可达的后续步骤。录制完整且标记为 `suspected_defect` 的用例，若 `coverage` 为 `full` 或 `partial` 且 `stepsJson` 非空，仍可随候选发布并在采用后导入。正式 UI 执行判定通过或失败。缺少步骤或已排除的录制不能借此导入。

## 退役范围与影响

- 删除 `ui_surface` → `ui_design` → 草稿 `ui_yaml` 三阶段流程，以及原来的 `ui_surface` 元素库导入和 `source-check` 接口。
- 移除默认技能 `mtx-extract-ui-test-surface`、`mtx-verify-ui-surface`、`mtx-map-functional-cases-to-ui-scenarios`、`mtx-generate-ui-test-case` 及其草稿补全和能力清单副本。
- 删除 Playwright MCP 录制引擎 `recorded_browser.py` 和引擎开关 `MTX_UI_RECORDED_ENGINE`。Playwright 继续承担独立回放和正式 UI 执行。
- 保留项目 UI 用例库、功能用例覆盖绑定、元素库和引用式 UI 测试集管理。生成导入写入用例库，可追加测试集引用，不写入元素库。
