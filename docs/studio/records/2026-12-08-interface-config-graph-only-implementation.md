# 接口配置视图仅保留依赖图：实施与验收

- 日期：2026-12-08
- 状态：已实施并通过评审 P1/P2 修复；全量 `npm run verify` 与定向浏览器复核结果见文末
- 分支：`xiaoming-vss/interface-config-page-cleanup`（评审 P1/P2 已修复，待按合入计划处理；当前未合入 `dev`）
- 状态标注：清单视图已退役；开发库无图候选数据清理已完成；游离接口保留并可见（仅在图下方折叠区）；DFMR 已于 2026-12-08 采用 `7720b70a` 为当前配置
- 关联：[清单视图退役盘点](2026-12-08-interface-config-page-cleanup-inventory.md) · [DFMR 依赖图检查](2026-12-07-dfmr-dependency-graph-check.md)

## 结论

接口配置只保留依赖图这一种编辑视图。旧清单表格、`查看接口清单 / 查看依赖图 / 配置场景依赖` 切换和「从接口库添加 → 加入清单」多选面板已删除。依赖图检查器承接配置级「从配置移除接口」，图下方仅在存在游离接口时显示可折叠的「未编入场景的接口」紧凑区；没有依赖图的版本显示只读完整选集。保存流程不自动剔除游离接口。

开发库的无图历史候选清理已完成：删除 3 行候选（`5ee3a355…`、`cf506660…`、`bd0feb12…`），并清空 DFMR 的 `interface_config` 当前槽。清理前已导出本地备份，未入库；审核回执保留。清理后当时 DFMR 无当前采用，唯一现存配置候选为有图的 `7720b70a…`；随后旧 match 运行新增 `d2a43b40…`（未采用、未修改），并按用户决定采用 `7720b70a…`。

## 实施内容

### 删除

- `InterfaceConfigWorkspace.tsx` 内的 `InterfaceConfigList` 表格，以及 `Table`、`TableColumnsType`、`Empty`、`Tag` 等专属导入。
- `useDependencyGraphView` 的 `view`、`graphShown`、`toggleGraph` 和三种切换文案。
- `useConfigWorkspace` 的 `picking`、`additions`、`cancelPicking` 及保存后的清理调用；`InterfaceConfigWorkspace` 的 `usePickerFocus`、旧接口库多选区。
- `InterfaceConfigWorkspace.test.tsx` 中依赖旧表格/多选面板的断言，改为依赖图、检查器、未编入区和只读回退。

### 保留与新增

- 依赖图编辑、保存草稿/放弃草稿、字段草稿冲突保护、候选版本令牌、采用、续跑、场景集合预览/导入继续使用原路径。
- 检查器步骤面板新增「从配置移除接口」；确认框标题「从配置移除接口？」，正文明确「这是配置级移除，不是『移除步骤』」，列出受影响场景、步骤、连线，并说明撤销只补回选集，不恢复被清理的步骤/连线。
- 移除成功后在正文顶部显示 `Alert`，提供「撤销补回」，走 `addInterfaceIds`；提示条与移除前的候选 ID 对齐，切换候选后不再显示。
- `ApiDependencyWorkspace` 在 `items` 中存在无步骤引用的接口时，于图下方渲染 `<details>` 紧凑区；摘要显示「未编入场景的接口」和数量，逐项显示名称、方法+路径、仓库、来源、可用性，并提供同一移除入口。没有游离接口时整块不出现。
- 无 `graph` 的版本使用 `InterfaceConfigSelectionReadOnly`：完整 `items` 列表、无图说明、只读标签，不提供添加或移除。
- 新增 `utils/dependencyGraph.ts` 的 `interfaceRemovalImpact`，由前端按图估算影响；写路径仍只用现有 `removeInterfaceIds` / `addInterfaceIds`。
- `docs/studio/UI-GUIDELINES.md` 的接口配置段落更新为图-only、检查器移除、未编入区、只读回退和不自动清理。

## 与 Demo 的偏差

Demo 原型与原型验收文件在方案选定后按仓库原型规则删除；以下是其方案与正式实现的差异。

| Demo | 正式实现 |
| --- | --- |
| 提供「从接口库补选」多选并「加入选集」 | 按最终口径删除；补接口只走图上「＋添加接口」 |
| 未编入区提供关键词搜索 | 未实现搜索；当前数据量下不需要，避免为新面板扩张 |
| 卡片右下直接「从配置移除」 | 入口统一在检查器；图内先选卡片再移除 |
| 移除即时生效并给撤销 | 仍即时写配置，但提示条说明撤销只补回选集；不恢复旧步骤/连线 |
| 历史采用 v2 有完整无图数据 | 开发库无图候选已清理；DFMR 现在只有 `legacySeed` 的 1 接口只读回退 |
| 匹配关闭时可手动从零建配置 | 未保留该入口；无当前配置且 `matchEnabled=false` 时只显示空态，属于需要产品确认的边界 |

## 验收要点

### 自动化

- `apps/studio` 使用 Node `22.23.1`，`npm run verify` 全量通过：233 个测试文件、1344 项测试通过；`type-check`、`lint`、大小预算、主题、CSS 预算/结构、边界、Tailwind、构建和 bundle 预算均通过。
- 新增用例：无图版本只读、未编入区移除 + 撤销、检查器移除 + 影响摘要、冲突后必须放弃过期图草稿、图内添加步骤保存、无游离接口时隐藏、只读角色隐藏移除入口、missing 接口反馈、当前采用的 derive 失败重试。
- 新增 `ApiDependencyCanvas.test.tsx` 真实画布用例，覆盖节点渲染、`＋添加接口`、选中节点和端口连线。
- 两个相关页面文件定向运行：82 项通过。

### 浏览器实测

| 场景 | 视口 | 结果 |
| --- | --- | --- |
| 有图候选（DFMR `7720`）打开图、检查器和未编入区 | 1440×950 浅/深 | 通过：3 个步骤、2 条连线、17 个游离接口；深色无横向溢出、无控制台错误 |
| 检查器移除接口、影响确认（不提交） | 1440×950 浅 | 通过：确认框列出 1 个场景、1 个步骤、1 条连线；取消后数据不变 |
| 未编入区显示与移除确认（不提交） | 1440×950 浅 | 通过：17 行、字段完整；确认框为 0 场景/0 步骤/0 连线 |
| 真实移除 + 撤销补回 | 1440×950 浅 | 通过（临时候选，测试后删除）：移除后 1 个步骤；撤销后选集恢复 2 个接口，但图仍只有 1 个步骤（确认撤销不恢复场景结构） |
| 有图候选编辑保存 | 1440×950 浅 | 通过（另一需求的临时候选，测试后删除）：添加场景后保存，服务端图变为 2 个场景 |
| 无图版本只读 | 1440×950 浅/深、390×844 | 通过：DFMR 当前槽为空，只读回退显示 `legacySeed` 的 1 个接口（Casdoor_Login），无添加/移除入口 |
| 窄屏 390×844 | 390×844 触屏，浅/深 | 通过：图、未编入区、移除确认框（374px 宽）均在视口内，无横向溢出 |
| P1/P2 定向复核 | 1440×950、390×844 | 通过：当前 7720 图正常；检查器确认框用「目标步骤、人工复核记录」的用户可读描述；临时候选移除后撤销自动展开并高亮「已补回」；撤销提示可关闭；无 console error、无横向溢出；临时候选已删除 |
| 查看本次提取、采用、生成 | 1440×950 | 部分：`开始生成` 已触发；清理后没有当前采用/提取续跑，随后已采用 `7720b70a`（`continueAfter=false`），当前配置已存在但无续跑，故 `查看本次提取` 仍未出现，相关 UI 由自动化测试覆盖。此次点击在 DFMR 的 legacy seed 上启动了旧 `match` 运行，后正常结束并新增 `d2a43b40` 候选；未手工改库 |

## 评审修复（第一轮 P1/P2）

- P1-1：空态按能力如实描述；`empty_repository_scope`/`api_interface_match_disabled`/`interface_unavailable` 三条错误文案改为维护仓库、管理员开启匹配、重新生成等真实动作；测试和 Panorama 断言同步。记录中明确这是对「匹配关闭时手工建配置并采用」的能力放弃，无图历史配置只能重新生成。
- P2-1：保留工作区测试的轻量画布替身，同时新增 `ApiDependencyCanvas.test.tsx` 真实画布用例，覆盖节点渲染、`＋添加接口`、选中和端口连线。
- P2-2：生成成功后自动切到新候选的断言替代 `legacySeed` 存在性断言，并验证「查看当前内容」可回到历史选择。
- P2-3：补充无游离接口隐藏、只读角色隐藏移除入口、`interfaceRemovalImpact` 步骤/连线单测。
- P2-5：从当前采用移除走 derive；derive 失败时确认框保留并提供「重试移除」，底部重试覆盖 derive；测试覆盖失败后重试。
- P2-6：记录补充恢复步骤和仓库内只读夹具 `components/__fixtures__/interface-config-no-graph.json`；CSS 注释改为「图」；分支合入表述修正；UI-GUIDELINES 补充从当前采用移除会派生新候选。
- 建议：撤销提示可关闭且按候选隔离，接口已被补回时改为状态文本；撤销后自动展开/高亮并提示步骤未恢复；检查器移除按钮 `aria-label` 带接口名；影响列表换行，文案用用户可读的目标步骤/人工复核；移除死属性 `data-highlight`；测试关闭按钮按文案限定到对应 Alert；missing 接口显示可见错误。后续验证不再写共享开发库，优先使用只读夹具/可丢弃副本。

## 第二轮聚焦复核（P2-7/P2-8/P2-9）

- P2-7：「重试移除」恢复 `error.command.id === shownId` 判定，底部重试只作用于失败的那个候选；新增「失败后切到另一个候选不出现重试移除」用例。
- P2-8：只读夹具改为全合成数据，20 个合成 `interfaceIds` 对应 20 个合成 `items`（假 ID、`demo-service`、`/api/demo/...`），只读清单实际显示 20 行；用例不再依赖真实候选、仓库或路径。
- P2-9：空态按 `canGenerate` 分支；能力开启但账号无 `execute` 时显示「当前账号没有生成权限或权限尚未加载」，不再出现「可生成但没有按钮」；新增对应用例。
- 建议 g–l：撤销提示/高亮按 `candidateId` 隔离；确认文案改为「目标步骤、人工复核记录」；移除死属性 `data-highlight`；测试关闭按钮按提示文案限定到对应 Alert；`useInterfaceConfig.test.ts` 用例名改为不承诺已删除入口；后续验证不再写共享开发库，优先只读夹具或可丢弃副本。

## 后续状态（2026-12-08）

- 旧 `match` 运行已正常结束，新增配置候选 `d2a43b400e424e218d9d293ab3e6118e`：30 个接口、有依赖图、11 个场景，未采用、未删除、未修改。
- 开启 `dependencyGraphEnabled` 时，自动匹配成功后工作区会自动切到新候选；右侧「查看当前内容」可回到历史选择，再点候选切回。
- 从当前采用版本移除会派生新的可编辑候选；derive 失败时确认框保留并提供「重试移除」，底部错误提示也覆盖 derive 重试。撤销提示条可关闭，成功后自动展开并高亮「未编入场景的接口」，并提示步骤/连线没有恢复。
- 按用户决定通过 `adoption/check` + `adoption` 采用 `7720b70a295746198cb831449c757602`：采用前 current 无 candidate（`currentToken=3cc20361d08747c5a5821a01c54c7871`），采用后 candidate=`7720b70a…`、`currentToken=a7b3568c0ddc4d5cb1242ae37cdbdb70`、26 个接口、5 个场景，`legacySeed` 已不再返回。
- 采用前后 `interface_config` 候选均为 2 个：`7720b70a` 与 `d2a43b40`；`d2a43b40` 的 candidate token 保持 `6639f1e7dc844a40a3b1d73c7a58a845`，未被改动，也没有产生新候选。

## 能力放弃：匹配关闭时的手工建配置

这不是新增功能未做，而是一次能力放弃。删除多选面板前，`matchEnabled=false` 且无配置时仍可从接口库手工建配置并采用；dev 上的 `allows manual startup with matching unavailable...` 用例保护的正是该路径。2026-12-08 用户决定只走自动匹配，不恢复该入口；空态和错误文案改为如实描述，无图历史配置现在只能重新生成，不能再就地编辑或补选。

## 已定结论

- **匹配关闭且无配置时的入口**：已定（2026-12-08，用户决定）不补从零建配置入口。`matchEnabled=false` 且没有任何配置时只显示空态并等待自动匹配能力开启；不新增后端契约，不恢复接口库多选或「新建空配置」。

## 待确认

1. **移除的清理范围**：前端影响摘要按图估算；后端实际会清理步骤、连线、场景输入、复核和排除列表，确认框与撤销文案按「只补回选集」表述，避免承诺恢复场景结构。
2. **撤销的服务端语义**：当前是再次写 `addInterfaceIds`，不是服务端事务回滚；如果候选在移除后又被他人修改，撤销按最新候选令牌走现有冲突处理。
3. **不可用接口**：无图只读视图只提示；图视图的采用预检仍由 `canAdopt` 检查全部 `items` 可用性，不因移除入口而放宽。

## 恢复与只读复核

运行时备份只在本机 `.scratch/config-cleanup-backup-20261208-153334.json`（0600，不随仓库分发）。后续同类只读验收不得再写共享开发库，优先使用本夹具或可丢弃的库副本。恢复步骤：

1. 仅在可回退的开发库副本执行，先停止写入并确认没有运行中的候选/采用；读取备份的 `targets`、`preCounts` 和 `references`。
2. 事务内按原 ID 重新插入 3 个 `ai_generation_candidates` 行（原 `content`、`chain_id`、`stage_id`、snapshot/attempt token、`derived_from_candidate_id`、`disposition`、`frozen_at` 等；5ee3 的父候选是 cf50），恢复 `ai_generation_stage_contents` 的原 `content`/`content_token`/`source_candidate_id`；这一步会把当前槽从 7720 回退到 5ee3，执行前要明确是否真要回退当前采用。审核回执原本未删，无需重建。
3. 提交后核对 3 个候选 ID、`interfaceIds` 数量（20/20/30）、当前采用槽和候选列表，再执行只读回退检查。

仓库内可复现的只读夹具：`apps/studio/src/features/ai-testing/components/__fixtures__/interface-config-no-graph.json`。它使用 20 个合成 `interfaceIds` 和 20 个合成 `items`（假 ID、`demo-service`、`/api/demo/...`），不再包含真实库标识，并让只读清单实际显示 20 行；对应的 `InterfaceConfigWorkspace.test.tsx` 用例验证无图、只读、20 行、无移除入口。开发库那 3 份无图候选已删除，不能只靠 `.scratch` 备份复现只读路径。

## 数据清理摘要

- 删除对象：3 个 `ai_generation_candidates` 行；清空 1 个 `ai_generation_stage_contents` 当前槽（新 `content_token`）。
- 未改任何存活行的 `derived_from`；保留 2 行 `ai_generation_review_receipts`；未新增 `ai_generate_imports`。
- 删除后 DFMR `GET .../interface_config/current` 返回无采用且不报错；`interface_extract/current` 返回 200 空槽；候选列表只剩 `7720`（DFMR）和 `4a8a`（另一需求）。
- 浏览器验收中临时创建的两个候选已全部删除；清理后 DFMR 候选回到 `7720`、另一需求回到 `4a8a`。随后旧 match 运行新增 `d2a43b40`（30 接口、有图），`7720` 已采用为当前配置；未修改 `d2a43b40`。
- 备份在本地 `.scratch/config-cleanup-backup-*.json`（0600），未提交、未放入 docs；如需恢复，先核对候选 ID 与 20 个 `interfaceIds` 再导入。
