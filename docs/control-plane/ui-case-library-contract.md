# UI 用例库、功能用例覆盖绑定与引用式 UI 测试集契约（第一阶段）

> 状态：现行 | 日期：2026-12-23 | 关联：[ADR 0094](adr/0094-ui-case-library-and-coverage-bindings.md)、[控制面上下文](CONTEXT.md)、[Studio 界面规范](../studio/UI-GUIDELINES.md)
>
> 本文是 `control-plane` 与 `studio` 并发实现的唯一接口与数据契约；所有响应沿用 `{code, message, data}` 信封与 camelCase 字段别名。

---

## 1. 数据模型与单一基线变更

所有结构变更同步写入 `apps/control-plane/src/testing_agent/models/` 与 `apps/control-plane/alembic/versions/20261103_0001_v1_baseline.py`（含完整表及字段中文注释）。

### 1.1 `ui_test_cases`（项目级 UI 用例库本体）
- 移除：`suite_id`、`enabled`、`order_no`、`uk_ui_case_suite_name`、`idx_ui_test_cases_suite_order`
- 字段：
  - `id`（内部主键）
  - `case_id` (`String(64)`, unique, NOT NULL)
  - `project_id` (`String(64)`, FK `projects.project_id`, `ondelete="RESTRICT"`, NOT NULL)
  - `software_repository_id` (`String(64)`, FK `software_repositories.software_repository_id`, `ondelete="SET NULL"`, nullable)
  - `requirement_id` (`String(64)`, FK `requirements.requirement_id`, `ondelete="SET NULL"`, nullable)
  - `module` (`String(120)`, NOT NULL, default `""`)
  - `name` (`String(120)`, NOT NULL)
  - `steps_json` (`JSON`, NOT NULL)
  - `invalidated_at` (`DateTime(timezone=True)`, nullable, indexed)
  - `created_at`、`updated_at`
- 唯一约束与索引：
  - `uk_ui_case_project_name (project_id, name)`
  - `idx_ui_test_cases_project_updated (project_id, updated_at, id)`
  - `idx_ui_test_cases_project_repo (project_id, software_repository_id)`
  - `idx_ui_test_cases_project_req (project_id, requirement_id)`

### 1.2 `ui_test_suite_items`（引用式 UI 测试集条目）
- 字段：
  - `id`（内部主键）
  - `item_id` (`String(64)`, unique, NOT NULL)
  - `suite_id` (`String(64)`, FK `ui_test_suites.suite_id`, `ondelete="CASCADE"`, NOT NULL)
  - `case_id` (`String(64)`, FK `ui_test_cases.case_id`, `ondelete="CASCADE"`, NOT NULL)
  - `order_no` (`Integer`, NOT NULL, default `0`)
  - `enabled` (`Boolean`, NOT NULL, default `True`)
  - `created_at`、`updated_at`
- 唯一约束与索引：
  - `uk_ui_suite_item_case (suite_id, case_id)`
  - `idx_ui_suite_item_order (suite_id, order_no, id)`
  - `idx_ui_suite_item_case (case_id)`

### 1.3 `ui_case_function_links`（N:M 功能覆盖绑定）
- 字段：
  - `id`（内部主键）
  - `link_id` (`String(64)`, unique, NOT NULL)
  - `project_id` (`String(64)`, FK `projects.project_id`, `ondelete="CASCADE"`, NOT NULL)
  - `ui_case_id` (`String(64)`, FK `ui_test_cases.case_id`, `ondelete="CASCADE"`, NOT NULL)
  - `function_case_id` (`String(64)`, FK `function_test_cases.case_id`, `ondelete="CASCADE"`, NOT NULL)
  - `coverage` (`String(16)`, NOT NULL, CHECK `coverage IN ('full', 'partial')`)
  - `source` (`String(16)`, NOT NULL, CHECK `source IN ('generated', 'manual')`)
  - `limitations` (`String(1000)`, NOT NULL, default `""`)
  - `synced_function_hash` (`String(64)`, NOT NULL, default `""`)
  - `reviewed_at` (`DateTime(timezone=True)`, nullable)
  - `created_at`、`updated_at`
- 唯一约束与索引：
  - `uk_ui_fc_link (ui_case_id, function_case_id)`
  - `idx_ui_fc_link_fc (function_case_id)`
  - `idx_ui_fc_link_project (project_id)`

### 1.4 `ui_test_suites` 与 `ui_test_case_runs`
- `ui_test_suites`：移除 `requirement_id`、`effective_import_id` 及其索引；保留 `project_id`、`name`、`description` 及浏览器配置字段。
- `ui_test_case_runs`：`suite_id` 改为 `nullable=True`（独立调试运行为空，测试集上下文跑时记录 `suite_id`）。
- 删除语义：
  - 删除 `Project` 检查项增加 `UiTestCase`；移除删除 `UiTestSuite` 时对 `UiTestCase` 的阻断。
  - 删除 `UiTestSuite` 仅清理其 `ui_test_suite_items` 和 `ui_test_suite_runs`，不删除 `ui_test_cases`。
  - 删除 `UiTestCase` 清理其 `ui_test_suite_items`、`ui_case_function_links`、独立运行记录与关联运行。
  - 删除 `FunctionTestCase` 同步清理其 `ui_case_function_links`。
  - 删除 `Requirement` 将 `UiTestCase.requirement_id` 置空；删除 `SoftwareRepository` 将 `UiTestCase.software_repository_id` 置空。
- `sprint_daily_metrics.list_latest_ui_suite_runs(sprint_id)` 直接按 `UiTestSuiteRun.sprint_id == sprint_id` 统计冻结快照。

---

## 2. 上游功能用例变更检测

- 纯函数 `function_case_sync_hash(case)` 计算 `sha256(canonical_json({"title": case.title, "content": case.content_json, "invalidated": case.invalidated_at is not None}))`。
- 绑定投影字段：
  - `needsReview: bool`：`fc.invalidated_at is not None or function_case_sync_hash(fc) != link.synced_function_hash`
  - `reviewReason: str`：上游失效时为 `"上游功能用例已失效，请确认解绑或同步失效 UI 用例"`；内容变更时为 `"上游功能用例内容已变更，请核对 UI 步骤与断言"`；无变更时为空串。

---

## 3. HTTP API 契约（`/v1`）

### 3.1 UI 用例库

| 方法与路径 | 权限 | 请求 / 响应契约 |
| --- | --- | --- |
| `GET /v1/projects/{project_id}/ui-test-cases` | `read` | Query: `softwareRepositoryId?`, `module?`, `requirementId?`, `bindingStatus?` (`all\|bound\|unbound\|needs_review`), `invalidated?` (`bool`), `keyword?`, `page=1`, `pageSize=20` (1..100)。响应 `{items: UiCaseLibraryItem[], total, page, pageSize}` |
| `GET /v1/projects/{project_id}/ui-test-cases/summary` | `read` | 响应 `{total, unboundCount, needsReviewCount, invalidatedCount, modules: [{name, count}]}` |
| `POST /v1/projects/{project_id}/ui-test-cases` | `write` | Body (`extra="forbid"`): `{name, stepsJson, softwareRepositoryId?, requirementId?, module?}`。响应 `UiCaseDetailResponse` |
| `POST /v1/projects/{project_id}/ui-test-cases/import` | `write` | 支持 JSON/YAML Body 或文件上传，写入项目 UI 用例库。响应 `UiCaseImportResponse` |
| `GET /v1/ui-test-cases/{case_id}` | `read` | 响应 `UiCaseDetailResponse`（含 `stepsJson`、`functionLinks`、`suiteRefs`） |
| `PATCH /v1/ui-test-cases/{case_id}` | `write` | Body (`extra="forbid"`): `{name?, stepsJson?, softwareRepositoryId?, requirementId?, module?}`（区分未提交与 `null` 清除）。响应 `UiCaseDetailResponse` |
| `DELETE /v1/ui-test-cases/{case_id}` | `write` | 响应 `{}` |
| `POST /v1/projects/{project_id}/ui-test-cases/batch-invalidation` | `write` | 沿用 `{caseIds, invalidated}` |
| `POST /v1/ui-test-cases/{case_id}/debug-run` | `execute` | Body: `{environmentId, liveDebug?, sprintId?, suiteId?, headless?, slowMoMs?, viewportWidth?, viewportHeight?, defaultStepTimeoutMs?}`。响应 `UiCaseRunResponse`（`suiteId` 可为 `null`） |

**核心对象结构**：
- `UiCaseFunctionLinkView`:
  `{linkId, uiCaseId, functionCaseId, functionCaseTitle, functionCaseModule, requirementId, requirementName, functionCaseInvalidated, coverage, source, limitations, needsReview, reviewReason, reviewedAt, createdAt, updatedAt}`
- `UiCaseSuiteRefView`:
  `{itemId, suiteId, suiteName, orderNo, enabled}`
- `UiCaseLibraryItem`:
  `{caseId, projectId, softwareRepositoryId, softwareRepositoryName, requirementId, requirementName, module, name, stepCount, invalidatedAt, createdAt, updatedAt, functionLinks: UiCaseFunctionLinkView[], suiteRefCount: int}`
- `UiCaseDetailResponse`:
  在 `UiCaseLibraryItem` 基础上包含 `stepsJson: list[Any]` 与 `suiteRefs: UiCaseSuiteRefView[]`。

### 3.2 N:M 功能用例覆盖绑定

| 方法与路径 | 权限 | 请求 / 响应契约 |
| --- | --- | --- |
| `POST /v1/ui-test-cases/{case_id}/function-links` | `write` | Body: `{functionCaseId, coverage: "full"\|"partial", limitations?: ""}`。响应 `UiCaseFunctionLinkView` |
| `PATCH /v1/ui-test-cases/{case_id}/function-links/{link_id}` | `write` | Body: `{coverage?, limitations?}`。响应 `UiCaseFunctionLinkView` |
| `DELETE /v1/ui-test-cases/{case_id}/function-links/{link_id}` | `write` | 响应 `{}` |
| `POST /v1/ui-test-cases/{case_id}/function-links/{link_id}/review` | `write` | Body 可省略。刷新 `synced_function_hash` 与 `reviewed_at`，响应 `UiCaseFunctionLinkView` |

**功能用例库扩展**：
- `GET /v1/projects/{project_id}/function-test-cases`（以及按套件/详情读取）新增可选 Query `uiCoverage` (`all|full|partial|none`)；
- 每条功能用例响应追加只读字段 `uiCoverage: {status: "full"|"partial"|"none", links: FunctionCaseUiLinkView[]}`，其中 `FunctionCaseUiLinkView` 为 `{linkId, uiCaseId, uiCaseName, uiCaseInvalidated, coverage, source, limitations, needsReview, reviewReason}`。

### 3.3 引用式 UI 测试集

| 方法与路径 | 权限 | 请求 / 响应契约 |
| --- | --- | --- |
| `POST /v1/projects/{project_id}/ui-test-suites` | `write` | Body: `{name, description?, headless?, slowMoMs?, viewportWidth?, viewportHeight?, defaultStepTimeoutMs?, screenshotPolicy?}`（不再接收 `requirementId`） |
| `GET /v1/projects/{project_id}/ui-test-suites` | `read` | 响应 `{items: UiSuiteResponse[], total}`；`UiSuiteResponse` 含 `itemCount: int`（引用用例数）及浏览器配置，不再返回 `requirementId`、`effectiveImportId` |
| `GET / PATCH / DELETE /v1/ui-test-suites/{suite_id}` | `read/write` | 维护测试集信息与浏览器配置；删除不删用例库本体 |
| `GET /v1/ui-test-suites/{suite_id}/items` | `read` | 响应 `{items: UiSuiteItemView[], total}`；每项含 `{itemId, suiteId, caseId, orderNo, enabled, caseName, module, softwareRepositoryId, softwareRepositoryName, stepCount, invalidatedAt, functionLinks, suiteRefCount}` |
| `POST /v1/ui-test-suites/{suite_id}/items` | `write` | Body: `{caseIds: string[]}`（批量勾选加入同项目 UI 用例，已存在跳过，按顺序追加 `orderNo`）。响应 `{addedCount, skippedCount, items: UiSuiteItemView[]}` |
| `PATCH /v1/ui-test-suites/{suite_id}/items/{item_id}` | `write` | Body: `{enabled: bool}`。响应 `UiSuiteItemView` |
| `PUT /v1/ui-test-suites/{suite_id}/items/order` | `write` | Body: `{itemIds: string[]}`（包含测试集全部条目 ID）。响应 `{items: UiSuiteItemView[]}` |
| `DELETE /v1/ui-test-suites/{suite_id}/items/{item_id}` | `write` | 仅移出引用并重排 `orderNo`。响应 `{}` |
| `POST /v1/ui-test-suites/{suite_id}/run` | `execute` | 仅执行 `item.enabled == True` 且 `ui_case.invalidated_at IS NULL` 的用例；所有有效启用用例为 0 且测试集非空时返回 400 `"UI 测试集没有可执行有效用例"` |

**已退役并移除的旧接口**：
- `POST /v1/requirements/{requirement_id}/ui-test-suites`
- `GET /v1/requirements/{requirement_id}/ui-test-suites`
- `POST /v1/ui-test-suites/{suite_id}/cases`
- `GET /v1/ui-test-suites/{suite_id}/cases`
- `POST /v1/ui-test-suites/{suite_id}/import`

### 3.4 需求详情 UI 生成导入（`kind = "ui"`, `stage = "ui_yaml"`）

- **预览**：`POST /v1/requirements/{requirement_id}/generation/ui/stages/ui_yaml/current/import/preview`
  - 请求体：`targetId` 改为可选（UI 导入忽略或传 `""`，主目标固定为当前需求所属项目 UI 用例库）；新增可选 `appendToSuiteId: str | None`、`selectedCaseNames: list[str] | None`。
  - 响应：除既有预览字段外，返回 `uiImportItems: [{name, module, stepCount, softwareRepositoryId, conflictCaseId, bindings: [{functionCaseId, functionCaseTitle, coverage, limitations}]}]`。
- **执行**：`POST /v1/requirements/{requirement_id}/generation/ui/stages/ui_yaml/current/import`
  - 请求体：沿用 `CurrentImportRequest`，`targetId` 对 `ui` 可为空串；新增可选 `appendToSuiteId: str | None`、`selectedCaseNames: list[str] | None`。
  - 行为：写入/覆盖项目 `ui_test_cases`，自动 upsert `ui_case_function_links`（`source="generated"`，保留手工绑定），若传 `appendToSuiteId` 则向该同项目测试集追加不重复引用。`generation_import_targets` 记录 `targetType="ui_case_library"`, `targetId=project_id`, `changedCaseIds=[...]`。

---

## 4. Studio 界面与交互要点

1. **顶栏导航**：`ASSET_LIBRARY_TABS` 在 `用例库` 后新增 `{ key: 'ui-cases', label: 'UI 用例库' }`（路由 `/asset-library?tab=ui-cases`）；新增步骤编辑路由 `/ui-cases/:caseId`。
2. **UI 用例库页面**：遵循元素库复合版面（外置 56px `tp-list-toolbar` + 左 256px 分组卡 + 右列表卡 + `ListPagination`）。
   - **点击行 / 用例名称**：打开 440px 右侧查看抽屉（基础信息、步骤只读预览、独立调试运行、N:M 功能绑定维护与确认复核、被引用测试集跳转、顶栏「编辑步骤」按钮）。
   - **点击行内编辑图标**：直接进入 `/ui-cases/:caseId` 步骤编辑页（带规范面包屑 `UI 用例库 › {case.name}`，复用现有 `UiStepEditor` / 流程画布 / 元素库选择 / 调试面板，同时支持编辑元信息与功能绑定）。
3. **测试 › UI 测试**：列表页保持 EntityCard B 方案（meta 展示「引用用例 / 编排范围」，移除需求筛选）；详情页接入规范面包屑 `UI 测试 › {suite.name}` + 「从 UI 用例库勾选引用」弹窗 + 顺序调整 / 集内启停 / 移出引用 / 批量运行。
4. **资产库 › 用例库**：新增 UI 覆盖筛选胶囊与「UI 自动化覆盖」列（完全/部分/未覆盖 + 绑定 UI 用例链接），详情抽屉支持静态绑定查看与快捷关联已有 UI 用例。
5. **需求详情 › UI 导入弹窗**：直接展示入库项目「UI 用例库」预览、自动提取的功能覆盖绑定及冲突检查，提供可选「顺手加入 UI 测试集」下拉选择。
