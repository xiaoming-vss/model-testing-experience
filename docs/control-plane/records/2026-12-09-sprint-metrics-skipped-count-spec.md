# 迭代每日指标跳过数单列（候选 D）设计规格

- 日期：2026-12-09
- 状态：草案（未实施）。现行行为仍是口径 A：`skipped` 计入「未执行」，见[迭代每日统计](../README.md#迭代每日统计)。
- 负责人：control-plane maintainers
- 来源：control-plane 只读代码评审的 P1「`skipped` 在三块指标里有三种口径」；口径收口为候选 A 后，用户要求把候选 D（跳过数单列）记成后续规格。
- 关联：[迭代每日统计](../README.md#迭代每日统计)、[ADR 0014 预发布阶段单一基线](../adr/0014-pre-release-single-baseline.md)、[数据库结构](../database-schema.md)、[高级测试报告技能](../../../apps/control-plane/default-skills/advanced-test-report-generator/SKILL.md)、[长期记录规范](../../records/README.md)
- 涉及项目：control-plane、studio、default-skills（由 ai-worker 运行时消费）
- 本文中的列名、字段名、组件名均为拟议设计；标为「现状」的路径与行号已按 2026-12-09 的 `xiaoming-vss/cp-rest-p1`（基于 dev `0089d69b`）核对。

## 1 背景与现状

2026-12-09 已按口径 A 统一三个采集器（提交 `02669cd3`）：`skipped` 不是执行证据，功能/API/UI 三块都把它算进「未执行」，于是 `executed + pending = total`、`success + failed = executed` 同时成立，日报三块可比。

A 解决了**数字互相矛盾**，但**信息有损**：`pending` 现在是「没跑的用例」的合并桶，日报无法区分：

- API/UI 运行里因「用例未启用」「前置失败且未开启 continueOnFailure」「运行被停止」而没有开始的用例（worker 与停止路径写入 `skipped`，`durationMs=0`）；
- 功能测试单里由人给出的终态结论「跳过」（`TestOrderEntryStatus.SKIPPED`，与运行域含义不同）；
- 真正还没轮到执行的 `pending`（未开始）。

结果是迭代复盘只能看到「未执行 N」，无法回答「N 里多少是停跑/未启用、多少是人工跳过」，也无法把跳过率作为质量或环境稳定性的指标。候选 D 用独立计数保留这部分信息，同时不改变 A 已经确定的 `executed`/`success`/`failed` 口径。

## 2 设计

### 2.1 结果归并

在 `services/sprint_daily_metrics.py` 的 `Outcome` 增加第四个取值 `SKIPPED`，`_OUTCOME_BY_STATUS` 把 `skipped` 映射到它；`TestMetrics` 增加 `skipped` 计数：

- `record(status)`：`skipped` → `skipped += 1`，不计入 `executed`/`success`/`failed`；
- `count(Outcome.SKIPPED, n)`：供 UI 的聚合计数使用；
- `finalize()`：`pending = max(total - executed - skipped, 0)`。

保持不变：`passed/success → PASSED`，`failed/error/timeout/canceled/blocked → FAILED`（阻塞仍算「未通过」）。

### 2.2 数据层

`sprint_daily_metrics` 增加三列，与现有 `*_total/executed/pending/success/failed` 命名对齐：

| 列 | 类型 | 可空 | 注释（与模型逐字一致） |
| --- | --- | --- | --- |
| `function_case_skipped` | `Integer` | 是 | 功能用例跳过数，按迭代快照口径统计；空值表示该快照未采集 |
| `api_case_skipped` | `Integer` | 是 | API用例跳过数，按迭代快照口径统计；空值表示该快照未采集 |
| `ui_case_skipped` | `Integer` | 是 | UI用例跳过数，按迭代快照口径统计；空值表示该快照未采集 |

选择**可空列**而不是「非空默认 0 + 一个 `skipped_metrics_collected` 布尔」：

- 表里已有 `bug_metrics_collected` + `bug_details_json` 的「历史未采集」先例（`models/sprint_daily_metrics.py`），响应里 `bug` 为 `null` 而不是 0；跳过数按同一语义处理，读者不会把「未采集」误读成「0 个跳过」。
- 三块分别可空，允许将来只回填其中一块而不伪造另外两块。
- 新写入的快照即使没有跳过也写 0，因此「非空 0」与「空值未采集」不存在歧义。

模型契约（`models/sprint_daily_metrics.py`）：`Mapped[int | None]` + `mapped_column(Integer, nullable=True, comment=...)`，注释、类型、可空性与基线逐字一致；列不设 `server_default`、不写 `DEFAULT 0`，避免把「未采集」伪装成「采集到 0」。该表的业务契约目前由模型注释与[迭代每日统计](../README.md#迭代每日统计)承载，`database-schema.md` 尚未登记此表，实施时若维护者认为需要，再加一段说明并链接本文。

**落库方式**：按 [ADR 0014](../adr/0014-pre-release-single-baseline.md)，首个公开发布前只保留一份可编辑基线，直接修改 `apps/control-plane/alembic/versions/20261103_0001_v1_baseline.py`：

- 在 `op.create_table("sprint_daily_metrics", ...)`（当前 `:790-922`）中，分别紧跟三处 `*_failed` 列之后插入三个 `sa.Column(...)`；
- 不新增 revision，迁移链保持单 head；`tests/test_initial_schema_migration.py` 校验「唯一 revision + 空库升级/降级往返」，`tests/test_schema_comments.py` 校验中文注释；
- 已有开发库不会因重新 `alembic upgrade head` 获得基线新列：按现有流程重建空库，或用一次性 `ALTER TABLE ... ADD COLUMN ... NULL` 补齐后跑 `python3 scripts/manage.py migrate --check` 做结构比对（参考 ADR 0042 对本地库的同类说明）；
- 若 D 在首个公开发布**之后**才实施，ADR 0014 已失效：改为新增一个 nullable `ADD COLUMN` 迁移、不写数据迁移，兼容策略与本文相同。

### 2.3 三个采集器的 skipped 来源

| 指标块 | 来源 | `skipped` 的含义 |
| --- | --- | --- |
| 功能 | `TestOrderEntry.status`（`repositories/sprint_daily_metrics.py::list_function_entry_statuses_by_sprint`） | 测试人员给出的终态「跳过」（人工结论，非运行失败） |
| API | 每个用例最新一条 `ApiCaseRun.status`（`list_latest_api_run_statuses`，排除 `live_debug`） | 该用例未运行：用例未启用、前置失败未继续、运行停止；worker 与 `services/test_run_stop.py` 写入 |
| UI | 每个测试集最新一次 `UiTestSuiteRun` 的 `skipped_count`（`list_latest_ui_suite_runs`） | 同上，按测试集运行聚合 |

三块语义并不完全相同（功能是人工结论，API/UI 是「没跑」），因此**不合并成一个总跳过数**，也不在本次记录里引入跳过原因码；如果以后需要「为什么跳过」，需要按用例保存原因快照，属另一个规格。

### 2.4 HTTP 契约

- `schemas/sprint_daily_metrics.py::TestMetricGroup` 增加 `skipped: int | None = None`（`to_camel` 下字段名仍是 `skipped`）。
- `services/sprint_daily_metrics.py::dump_metric` 在 `function`/`api`/`ui` 三个分组里输出 `"skipped": metric.<block>_case_skipped`；历史行输出 `null`。
- 语义（写入方保证，读取方按此展示）：新快照 `total = executed + pending + skipped`、`executed = success + failed`；历史快照 `skipped = null`，其 `pending` 仍按口径 A 包含跳过（`total = executed + pending`）。
- 兼容等级：纯新增响应字段，未改名、未改类型、未改结构；按[响应字段兼容检查清单](../../agents/api-change-checklist.md)逐项核对（消费方允许扩展、旧请求不传新字段、空值语义明确）。
- 请求模型 `SprintDailyMetricRequest` 不变（服务端始终按本地数据重算）。

### 2.5 下游

**Studio 仪表盘**（`apps/studio/src/features/projects/`）：

- `domain/projects/types.ts::SprintDailyMetricsTestStats` 增加 `skipped?: number | null`；
- `utils/sprintMetrics.ts::testStats` 输出 `skipped: stats?.skipped ?? null`，`unexecuted` 继续取 `pending`（新快照里已是纯「未开始」）；
- `SprintDashboardCards.tsx::SprintHealthSummary`：在「未执行/已执行/成功/失败」之后增加第五个图例「跳过 N」，进度条改为三段（已执行、未执行、跳过），`executionPercent` 不变；只有该快照至少一块 `skipped !== null` 时显示，否则保持今天四图例的样子；
- `SprintDashboardCards.tsx::TestExecutionOverviewCard`：表格由 6 列扩为 7 列（类型、总数、已执行、未执行、跳过、成功、失败），跳过列用 `MiniProgress` + `var(--srf-result-skipped)`（亮色 `#bfbfbf`、暗色 `--gh-muted`，不需要新增色值）；窄屏沿用现有横向滚动容器；响应式断点遵循 [UI 规范](../../studio/UI-GUIDELINES.md)（1180/900/680）。
- `SprintTrendCharts.tsx` 可选增加「跳过」折线，若加就必须使用同一色变体；
- 若图表需要独立 token，在 `utils/sprintChartTheme.ts` 增加 `skipped: 'var(--srf-result-skipped)'`，不写死十六进制，保证 `npm run check:theme` 通过。

**报告技能**（`apps/control-plane/default-skills/advanced-test-report-generator/SKILL.md`）：

- `## Field Meaning`：说明 `function.skipped` / `api.skipped` / `ui.skipped`，明确「null 表示该快照未采集，不要当成 0」；
- `## Derived Metrics`：新增「跳过率 = `skipped / total * 100`」；执行率与通过率公式不变（`executed` 已不含跳过）；
- `## Senior Testing Expert Judgment Rules`：新增一条——`skipped > 0` 时必须说明跳过来源（未启用、前置失败、人工跳过），且跳过用例不得写作「已执行」或「通过」证据；`skipped` 为 null 时不输出跳过统计、不推断原因。既有「执行率 < 80% 判证据不足」的判定保持；
- `## Output Template` 的 2.2 测试类型覆盖表增加「跳过」列：`| 测试类型 | 用例总数 | 已执行 | 未执行 | 跳过 | 通过 | 失败 |`，并把「未执行」在 `Field Meaning` 中重新定义为「未开始」；
- 报告历史（`ai_generate_tasks` 里已生成的 Markdown）不重写、不补列，旧报告的结论仍按当时快照成立。

**PDF / HTML 导出**：

- 平台目前只有 PDF 导出（`services/test_report_pdf.py::markdown_to_pdf_bytes`，路由 `GET /v1/test-report-generate-runs/{run_id}/pdf`，Studio 按钮「导出 PDF」），它把模型输出的 Markdown 表格按列渲染，**新增一列不需要改代码**；
- **当前不存在 HTML 报告导出**：Studio 只在页面内渲染同一份 Markdown（`SprintReportMarkdownModal.tsx`）。因此「导出 HTML 报告」无需改动；若以后新增 HTML 导出，同样消费这份 Markdown，仍不需要按字段改。

### 2.6 兼容与历史数据

- **不回填历史快照**：快照是时点数据，来源运行状态之后会变化，重算等于改写历史并混用新旧口径。历史行 `skipped` 保持 `NULL`。
- **读取方降级**：`skipped` 为 `null` 时，Studio 隐藏跳过图例/列，报告不输出跳过列与跳过率；`pending` 仍表示「含跳过的未执行」，与 A 的展示一致。
- **新写入规则**：服务端每次采集都写三块的真实计数（含 0），所以 `NULL` 只可能出现在本次上线之前的快照，无需额外版本标记。
- **发布顺序**：control-plane 先上（响应多出字段，旧 Studio/技能忽略即可）→ 发布 default-skills 到 ai-worker 技能库并回读校验 → Studio 展示跟随。回滚 control-plane 不需要回滚前两者（新增字段读取方要容忍缺失，这与「字段为 null」共用同一降级分支）。

## 3 影响面与验收

### 3.1 跨项目契约与通知

本变更同时触及数据模型和跨项目响应契约，按[规范变更检查清单](../../agents/domain.md#规范变更检查清单)：

1. 先在 `docs/control-plane/adr/` 新增 ADR（取下一个可用编号，当前最大为 0051；标题类似「迭代每日指标单列跳过数」），记录：三列可空、历史行不采集、`pending` 重新定义为「未开始」、响应新增可空 `skipped`、读取方降级规则；同步 `docs/control-plane/ADR.md` 索引。
2. 用[响应字段兼容检查清单](../../agents/api-change-checklist.md)记录新增字段的消费方核对结果。
3. 通知消费方：Studio（`SprintDailyMetricsTestStats` 与仪表盘）、AI Worker 技能库维护者（`advanced-test-report-generator` 的发布与重启）。
4. 更新规范正文：[迭代每日统计](../README.md#迭代每日统计)（口径从 A 扩为 A + 单列）、必要时 `database-schema.md` 登记该表；本文在实施完成后标记为「已实施」，结论以新 ADR 与正文为准。

改动清单（实施时逐项核对）：

- control-plane：`models/sprint_daily_metrics.py`、`alembic/versions/20261103_0001_v1_baseline.py`（或发布后的新 revision）、`services/sprint_daily_metrics.py`、`schemas/sprint_daily_metrics.py`、`tests/test_sprint_daily_metrics_service.py`、`tests/test_initial_schema_migration.py`／`tests/test_schema_comments.py`（如结构断言需要跟随）、`docs/control-plane/README.md`、新 ADR。
- studio：`domain/projects/types.ts`、`features/projects/utils/sprintMetrics.ts`、`features/projects/components/SprintDashboardCards.tsx`、（可选）`SprintTrendCharts.tsx`、`sprintChartTheme.ts`，以及对应组件测试与视觉验收记录。
- default-skills：`advanced-test-report-generator/SKILL.md`；发布后用 `cli.skills` 同步并逐文件回读路径与 SHA-256（根 `AGENTS.md` 的默认技能同步要求）。

### 3.2 验收标准

1. **三块可比**：新快照三块均满足 `total = executed + pending + skipped`、`executed = success + failed`，且 `skipped` 只来自 2.3 列出的来源。
2. **单列可见**：Studio 健康摘要与测试执行概览展示跳过数；报告模板输出「跳过」列与跳过率（示例快照至少覆盖跳过 0、跳过 >0、`skipped = null` 三种）。
3. **历史兼容**：`skipped = null` 的快照在响应、Studio、报告三处都降级为口径 A 的展示，不出现伪造的 0，也不改写已生成报告。
4. **结构一致**：空库 `alembic upgrade head` 后 `python3 scripts/manage.py migrate --check` 零差异；三列的类型/可空性/中文注释与模型逐字一致；单 revision 测试与注释测试通过。
5. **Studio**：`npm run verify` 通过（含 size/theme/css/boundaries/tailwind），1440/1180/900/390 四档宽度 × 深浅色人工核对健康摘要、概览表与趋势图，窄屏无横向页面滚动或文字截断。
6. **技能**：技能结构校验通过；发布后回读文件路径与 SHA-256 一致；用真实或固定样例快照生成一次报告 PDF，确认「跳过」列与判定文字正确。
7. **回归**：control-plane `python scripts/check.py --fast` 全绿，含 `test_sprint_daily_metrics_service.py` 的 skipped 三块一致性断言（含 `skipped = null` 历史行）；报告历史旧行不被改动。

## 4 现在不做的理由与触发条件

不做（保持口径 A）的理由：

- A 已经消除了「同一状态三种口径」的错误数字，D 增加的是**诊断信息与趋势能力**，不修正任何错误结论；
- 成本跨三个项目：唯一基线改动、响应契约与 ADR、Studio 布局与主题验收（四档宽度 × 深浅色）、默认技能重新发布并回读 SHA-256；
- 跳过原因本身仍不落库，D 只能回答「有多少」，回答不了「为什么」，收益有上限。

值得做的触发条件（满足其一再启）：

1. 产品/复盘明确要回答「未执行为什么这么多」，或把跳过率纳入迭代或发布指标；
2. 评审中出现「停跑/未启用/人工跳过」被混在一起导致结论争议，需要报告区分；
3. 需要在多个迭代之间比较跳过趋势（此时只有单列计数才够用）；
4. 首个公开发布已经完成（此后实施必须走增量迁移，应与本规格一并重新评估成本）。

配套但不包含在本规格内的后续项：若需要跳过原因或按用例的跳过明细，另建规格（按用例保存原因快照，避免快照只留计数）。
