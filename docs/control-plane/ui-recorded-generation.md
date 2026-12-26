# UI 录制生成

需求生成链中，UI 只有「UI 录制生成」一个阶段（`kind: "ui"`、`stage: "ui_yaml"`、`uiWorkflowVersion: "ui_recorded/1.0"`）。每次运行生成一份候选。决策见 [ADR 0096](adr/0096-single-stage-browser-use-ui-recording.md)。

## 发起录制

1. 在 Studio 选择当前需求下的有效正式功能用例（`functionCaseIds`）、测试环境（`environmentId`）和个人模型授权。默认只读（`read_only`），需要普通测试写入时显式选择 `allow_write`。临时登录说明仅供本次尝试使用。
2. 如需源码辅助，通过 `GET /v1/requirements/{requirementId}/generation/ui/source-options` 选择当前画像中的前端仓库。控制面冻结仓库、分支及具体提交。未绑定时可直接录制，无需仓库画像或 GitLab 授权。详见[仓库画像](../ai-worker/repository-profile.md#ui-生成消费方式)。
3. AI Worker 用 Browser-Use 在测试环境探索，依据操作时的 DOM 合成定位器和平台步骤。控制面将步骤交给 `api-ui-worker` 用 Playwright 独立回放。录制技能 `mtx-record-ui-test-case` 保留 `SKILL.md` 与 `prompts/repair.md`，只依据回放证据修复定位或等待。

## 审核与导入

Studio 按功能用例展示 `uiRecordedCases`（`ui_recorded_cases/1.0`）中的步骤映射、覆盖范围、限制和回放结果。现场数据或断言与预期不一致时，录制保留原始预期和证据并继续探索。禁止用实测值替换预期来消除差异。

| 录制结果 | 发布到候选 YAML 并在采用后导入的条件 |
| --- | --- |
| `verified`、`partial` | 覆盖为 `full` 或 `partial`，且独立回放成功 |
| `suspected_defect` | 已完成录制，覆盖为 `full` 或 `partial`，且 `stepsJson` 非空。保留原断言，交由正式 UI 执行判定通过或失败 |
| `blocked`、覆盖为 `excluded` 或无步骤 | 不导入。查看原因并按需重录 |

控制面校验候选 YAML 与可导入的录制结果一致。采用后先预览同名冲突及覆盖绑定，再将所选用例导入[项目 UI 用例库](ui-case-library-contract.md)，可同时追加到同项目 UI 测试集。[元素库](ui-element-library.md)独立维护，录制和导入均不写入元素库。
