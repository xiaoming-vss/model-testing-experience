# 2026-12-08 接口配置匹配优先实施与验收

- 状态：已实现，待合入
- 分支：`xiaoming-vss/interface-config-match-first`（基线 `7aa6d726`）
- 关联：[仅保留依赖图实施](2026-12-08-interface-config-graph-only-implementation.md) · [清单视图退役盘点](2026-12-08-interface-config-page-cleanup-inventory.md) · [契约](../../control-plane/api-interface-config-contract.md)

## 1. 背景

「接口配置」阶段此前的页面主体是一列「场景缺口」（缺输入、需求待确认、比较上限），一次 20 条以上，把这一阶段真正要回答的问题——这个需求关联到哪些接口、哪些需求动作还没有接口——淹没了。用户口径：**本阶段只关心接口**。

## 2. 已确认口径

1. 本阶段只关心接口。
2. 匹配结论前置：图上方一条结论条，一句话 + 数字（匹配到 N 个接口、覆盖 X / Y 个需求动作、Z 个未覆盖），可展开「已覆盖动作 / 未覆盖动作 / 接口依据」三个页签。
3. 「场景缺口」整块从本页移除，图和检查器里都不再出现缺输入、需求待确认、比较上限。
4. 未覆盖动作可一键补接口：只补进配置选集、不自动编入场景、派生新候选而不改当前采用。
5. 材料缺失类原因要能定位到需求材料位置；本版只显示冻结的定位器与原文摘引并提供复制，**不跳转材料阅读器**（已知边界）。
6. 生成前检查只做页脚一行「预览生成前检查（N 项）」+ 只读抽屉，标注本阶段不处理；不加常驻徽标、不做采用前弹窗。
7. 依赖图、检查器、＋添加接口、未编入场景区、从配置移除接口、当前采用/其他候选、生成 dock 的行为不得退化。
8. 390 窄屏与深色/浅色都要通过。

## 3. 后端：只读的 matchReport 投影

- 涉及 `domain/api_interface_config.py`、`schemas/api_interface_config.py`、`services/api_interface_config.py`；**不动写入路径、无迁移、无表结构变更**。
- `InterfaceConfigView.match_report` 可选，`current`、候选详情、历史来源共用同一投影；没有匹配尝试时返回 `null`。
- 数据来源是候选快照 `source.matchAttemptId` 指向的匹配尝试：`output_content`（`MatchOutput`）与 `input_snapshot_json.apiMatchInput`（材料块与接口目录）。
- 覆盖按**当前选集**重算：从配置移除接口后同一动作 `coverage` 变空、原因为 `excluded`；重新加入即恢复。未覆盖原因取 `unmatched`、`search_incomplete`、`direct_reference_unresolved`、`not_selected`、`excluded`、`interface_unavailable`，其中后三者由当前选集与定义可用性派生，判定优先于 worker 的 `limit_reached`/`direct_reference_unresolved` 码；`reasonDetail` 在选集无法解释时带出首个非 `limit_reached` 缺口说明与证据不足候选数，与契约文档一致。
- 每个动作给出 `order`、场景、`verb`/`object`、`required`、冻结材料（`sourceBlockId`/`locator`/`quote`）、`coverage`（`fit`、版本漂移标记、字段证据、原文摘引）、可补选 `candidates` 与原因。
- 为稳定响应做截断：每动作最多 2 条材料、6 条字段证据、3 条摘引、8 个可补选接口。
- 动作支持判定抽成共享函数 `interface_support_by_action`，发布与报告同源，每个请求只计算一次并传入 `match_report`；`test_support_rule_assigns_direct_semantic_and_possible_roles` 固定 direct/semantic/possible 角色并确认 conflict、仅名称证据与比较上限动作不入选，`test_publish_membership_takes_only_role_backed_interfaces` 断言 publish 所用成员判定函数，因此共享规则回归时两条测试都会失败（两者不再互相比较 wrapper 与其实现）。

## 4. 前端

- 新增 `InterfaceConfigMatchSummary.tsx`：结论条 + 三页签（定位到图中步骤、未覆盖原因与补选、接口依据按接口展开证据）。
- 新增 `InterfaceConfigPreflight.tsx`：页脚一行 + 只读抽屉，按输入 / 状态前置 / 业务前置分组，只提供定位，无编辑入口。
- 新增 `useInterfaceConfigAside.ts`：窄屏检查器抽屉。
- 删除 `ApiDependencyWorkspace.tsx` 里的 `ScenarioGaps` 缺口块；「撤销失效人工说明」迁到步骤检查器的业务前置说明区，保持可达。
- 补接口走现有 `addInterfaceIds`（派生或更新候选），不自动编入场景。
- 评审修复（P2 与低成本建议）：结论条接口数改为 `coverage` 去重命中数，选集条数只在无匹配记录降级文案里使用；页签数字分别带「个动作」「个接口」单位；`reasonDetail` 原样展示，比较不完整的动作没有可直接补选的接口、只提供「查看接口依据」入口；仅当原因可追溯到已移除接口或证据不足候选时，原因文案才点名图上「＋添加接口」；补选提示区分「已补入正在查看的候选 X」与「已派生新候选 X」；生成前检查「在图中定位」后关闭抽屉；900px 及以下检查器抽屉关闭后再次点击同一节点会重新打开；删除 `CoveredRow` 的 `disabled={!action.coverage.length}` 死条件。

## 5. 与 Demo 的偏差

| Demo | 实现 | 原因 |
| --- | --- | --- |
| 未覆盖行上直接“补接口”按钮 | 结论条页签内操作，确认后走 `addInterfaceIds` | 与现有候选写路径一致，避免复制写入逻辑 |
| 材料位置可点击跳转 | 只显示定位器 + 引文 + 复制 | 阅读器无 block 锚点，跳转会扩大范围（已知边界） |
| 生成前检查在图下方可折叠块 | 页脚一行 + 只读抽屉 | 用户确认口径第 6 条：不占页面常驻位置 |
| 无匹配记录时三页签空态 | 降级为「N 个接口 · 该配置没有匹配记录」 | 不伪造覆盖数字 |

## 6. 已知边界

- 材料深链未做，只到定位器 + 引文级别。
- 手工创建或历史来源配置没有匹配尝试，结论条降级为接口数量。
- `matchReport` 依赖匹配尝试的冻结输出；尝试产物被清理时返回 `null`，页面按无匹配记录降级。

## 7. 验证

- 后端：`apps/control-plane` 下 `pytest tests/test_api_interface_config_report.py tests/test_generation_candidate_workflow_e2e_api.py` → 120 passed、43 skipped；评审修复轮补 P1-1/P2-4 用例后重跑为 122 passed、43 skipped，并用 DFMR `7720b70a` 只读复核了移除/补回与未覆盖原因区分度。
- 前端：`apps/studio` 全量 `npm run verify`（Node 22.23.1）→ 233 文件 / 1347 项通过。
- 前端评审修复轮：`InterfaceConfigWorkspace.test.tsx` 50 项通过（新增结论条命中数、比较不完整原因文案、派生候选提示、窄屏抽屉关闭后重开、生成前检查定位后关闭抽屉）；全量 `npm run verify` → 233 文件 / 1350 项通过。该轮首次全量运行曾在 `RequirementGenerationPanorama.test.tsx` 的「从选接口确认匹配后打开本次接口配置提取候选」上出现一次 `findByRole` 超时，属当次本地环境的时序抖动（delta 复核在 Node 22.23.1 同版本全量运行未复现）。
- 窄屏视觉：本修复轮未启动 dev server 复测 390/900（工作区未配置后端与本地运行环境），抽屉重开及结论条/页签文本以组件测试为证据；390 无横向溢出的浏览器结论沿用上一轮验收。
- 浏览器：1440 / 1180 / 900 / 390 与深色、浅色；覆盖结论条折叠与三页签、未覆盖动作补选后的计数与候选类型提示、接口依据展开、页脚生成前检查抽屉、图内增删步骤与连线、移除接口与撤销、候选切换、390 检查器抽屉；无 console error、无横向溢出。
- 验收期间未向共享开发库写入数据；需要写入的路径用只读夹具或可丢弃副本。

## 8. 原型收尾

确认后按仓库原型规则删除了 Demo HTML 与验收原型文件，结论并入本记录；验收脚本保留在 gitignored 的 `.scratch/acceptance`，不入库。

## 9. 二级评审 P1 修复（2026-12-09）

评审结论见本分支的只读审查，本轮只修控制面接口配置面与前端匹配结论的 P1，P2 只汇总不改。

- **未覆盖原因不再误报**：`_report_reason` 的兜底 `unmatched` 只保留给「材料没有给出任何接口引用」的动作。冻结仓库未完整查询（worker `repository_search_incomplete`）与比较上限同属 `search_incomplete`，`reasonDetail` 带出该缺口说明；材料给出引用但控制面无法在原文与接口库中唯一闭合时归入 `direct_reference_unresolved`。`interface_support_by_action` 因此返回未闭合引用的**动作集合**而不是单一布尔，`match_report` 用逐动作标志决定原因。
- **字段证据只收已证实的差异**：`MatchReportField` 增加 `judgment`（`supports`／`matches`），`judgment: unknown` 的差异不再作为命中字段输出，改为 `coverage.unverifiedFields` 计数；证据页签给每行加「支持／字段匹配」标签，并显示「另有 N 项字段差异无法判断，未计为证据」。
- **支撑关系每个请求只算一次**：删除 `related_interfaces` 与 `related_interfaces_by_action` 两层包装，发布路径只调用一次 `interface_support_by_action`，把同一份角色表传给 `project_match_graph`；读路径原本已复用同一份结果。
- **写入回执收窄为候选标识与版本**：POST／PATCH 返回 `{candidateId,candidateToken,snapshotId,currentAttemptId,replayed}`，不再带回 `content`／`interfaceConfig`／`matchReport`，也不再重复序列化 graph／validation 或把本阶段已隐藏的场景缺口与集合计划送回浏览器；派生回执保持原字段。Studio 只读回执里的 `candidateId`，随后按候选 ID 重新读取明细。改动前已保存的回执仍在读取侧归一，避免旧请求重放报错。
- **定位与「已补回」拆成两条通道**：`restoredInterfaceId`（撤销补回才显示「已补回」）与 `locatedInterfaceId`（定位高亮，按当前候选作用域）分开；定位改为按画布实际渲染的 `fields.scope.graph` 解析，草稿里新增的步骤可以定位到，草稿里删掉的步骤落回「未编入场景的接口」。窄屏检查器「关掉后重开同一节点」已由上一轮修复覆盖，本轮未重复实现，用例保留。

验证：`apps/control-plane` 下 `python scripts/check.py --fast` → ruff／format／mypy 通过、1983 passed、1 skipped；`pytest tests/test_api_interface_config_report.py tests/test_generation_candidate_workflow_e2e_api.py` → 12 passed、114 passed、43 skipped。`apps/studio` 全量 `npm run verify`（Node 22.23.1）→ 233 文件 / 1353 项通过，体积预算未放宽；`InterfaceConfigWorkspace.test.tsx` 53 项通过（新增「定位不打已补回标签」「草稿新增步骤后定位」「草稿删除步骤后定位」三条回归用例，并确认窄屏抽屉用例覆盖关闭后重开同一节点）。本轮未向共享开发库写入数据。
