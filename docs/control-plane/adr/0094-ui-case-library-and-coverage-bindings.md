# ADR 0094：UI 用例库、功能用例覆盖绑定与引用式 UI 测试集

- 状态：已接受
- 日期：2026-12-23
- 取代：UI 测试用例强归属单个 UI 测试集及需求级 UI 测试集写入入口
- 被取代：—
- 关联：[控制面领域上下文](../CONTEXT.md)、[UI 用例库契约](../ui-case-library-contract.md)、[数据库结构描述](../database-schema.md)、[Studio 界面规范](../../studio/UI-GUIDELINES.md)

## 背景

此前 `ui_test_cases` 通过必填外键 `suite_id` 强归属单个 `ui_test_suites`，而 `ui_test_suites` 又同时承担了需求导入落点（`requirement_id` / `effective_import_id`）、用例归属容器和浏览器执行编排三种职责：

1. 需求详情的 UI 三阶段生成在 `ui_design` 阶段已经建立了完整的「正式功能用例 → UI 场景」映射（含 `caseId`、`coverage: full|partial` 与 `limitations`），但在 `ui_yaml` 导入正式 `ui_test_cases` 时这些映射全部丢失，正式资产之间无法追溯自动化覆盖度。
2. 一条 UI 用例只能属于一个测试集，无法跨需求自由编排到冒烟、全量回归或 CI 等多个执行集中，也无法脱离测试集在项目级检索和独立调试。

## 决策

### 1. UI 用例库作为项目级一等正式资产

- `ui_test_cases` 移除 `suite_id`、`enabled` 与 `order_no`，直接归属项目（`project_id`，名称在项目内唯一 `uk_ui_case_project_name`），增加可选前端应用关联（`software_repository_id`）、可选来源需求（`requirement_id`）及业务模块（`module`）。
- 正式 UI 用例支持在「UI 用例库」直接创建、编辑、批量失效/恢复、独立调试运行（`ui_test_case_runs.suite_id` 可空，控制面在无测试集语境下下发默认浏览器配置，`api-ui-worker` 协议保持兼容）。

### 2. UI 用例与功能用例的 N:M 覆盖绑定

- 新增 `ui_case_function_links` 独立表记录 `ui_case_id ↔ function_case_id` 的多对多覆盖关系，包含 `coverage`（`full` / `partial`）、`source`（`generated` / `manual`）、`limitations`、`synced_function_hash` 与 `reviewed_at`。
- 查询绑定时根据当前功能用例的标题、内容及失效状态重新计算摘要并与 `synced_function_hash` 比对，实时派生 `needsReview` 与原因，支持人工确认复核刷新基线，避免冗余脏写。
- 需求详情 `ui_yaml` 预览与导入直接从冻结的 `source_snapshot`（`config.uiDesign`、`source.functionalCases`、`source.sourceRepository`）确定性还原覆盖绑定、模块与前端仓库，**无需修改 `ai-worker` Skill 与 YAML 协议**。导入直接写入项目 UI 用例库，覆盖更新时保留原 `case_id`、测试集引用及人工添加的其他绑定，并允许可选顺手追加引用到指定 UI 测试集。
- 功能用例库仅展示静态覆盖关系（完全覆盖 / 部分覆盖 / 未覆盖及绑定跳转），不混入跨迭代或跨环境的模糊执行结果；迭代内测试单的自动化执行联动留待二期实施。

### 3. UI 测试集退回纯引用式执行编排容器

- `ui_test_suites` 移除 `requirement_id` 与 `effective_import_id`，保留项目归属与浏览器执行配置。
- 新增 `ui_test_suite_items` 引用表（`suite_id`、`case_id`、`order_no`、`enabled`），维护集内顺序与集内独立启停；同一条 UI 用例可被多个测试集复用。
- 删除 UI 测试集或移出测试集条目只移除引用记录，不删除 `ui_test_cases` 本体；批量运行跳过集内停用或本体已失效的用例。
- 按变更清理规则，同步移除旧的需求级 UI 测试集路由（`/v1/requirements/{requirementId}/ui-test-suites`）及旧的测试集内建/导入用例路由（`/v1/ui-test-suites/{suiteId}/cases`、`/v1/ui-test-suites/{suiteId}/import`）。

## 影响与迁移

- 遵循预发布单一基线策略（ADR 0014），直接更新 `alembic/versions/20261103_0001_v1_baseline.py` 与 ORM 模型，并补齐表及字段中文注释。
- Studio 顶栏「资产库」浮层在「用例库」后新增「UI 用例库」，采用元素库同款复合版面与 440px 右侧查看抽屉，行内编辑直达独立步骤编辑页 `/ui-cases/:caseId`；「测试 › UI 测试」升级为纯项目级引用式测试集卡片与面包屑详情编排。
