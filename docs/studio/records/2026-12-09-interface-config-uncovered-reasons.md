# 2026-12-09 接口配置「未覆盖原因」补全

- 状态：已实现，待独立只读评审；不合入 dev
- 分支：`xiaoming-vss/interface-config-uncovered-reasons`（基线 `3a9c773f`）
- 关联：[匹配优先实施与验收](2026-12-08-interface-config-match-summary.md) · [契约](../../control-plane/api-interface-config-contract.md) · [UI 规范](../UI-GUIDELINES.md#接口配置提取)

## 1. 背景

事项 38 合入后的复核指出匹配结论条「未覆盖动作」存在两个真实缺口：

1. **命中接口被错标**：命中接口如果定义已更新（版本漂移），或不再绑定到当前仓库，会被判成 `not_selected`，文案是「检索到可用接口，但都不在当前配置选集里」；同时因为只把「证据充分且定义未漂移」的接口放进 `candidates`，这些命中不出现在任何补选入口里。用户看到「有接口但不在选集」，却找不到可操作对象。
2. **证据不足的候选不可见**：`needs_choice` 动作里被证据充分规则过滤掉的评估只被计数成一句「另有 N 条候选评估证据不足……」，不显示具体接口；计数还把已在选集里的评估算进去，出现「让你补选，但那些接口本来就在选集里」的误导。

本次只修显示与读取投影：不改写入路径、不加迁移、不改匹配 worker 的判定规则。

## 2. 口径与设计

### 2.1 未覆盖原因（判定顺序仍为「选集状态优先于 worker 码」）

| reasonCode | 含义 | 数据 |
| --- | --- | --- |
| `not_selected` | 命中接口在选集外且可直接补选（证据充分、定义未漂移） | `candidates` 带 `status=ready` |
| `version_drift` | 命中接口定义在匹配后已更新 | `candidates` 带 `status=drifted`、`matchedRecordVersion` 与当前 `recordVersion` |
| `excluded` | 命中接口已从选集移除 | `candidates` 为空，`reasonDetail` 指向图上「＋添加接口」补回 |
| `interface_unavailable` | 当前选集里的命中接口定义不可用 | 选集面板同时显示不可用 |
| `unbound` | 命中接口未绑定到当前仓库或已从接口库移除 | `candidates` 带 `status=unbound`，只展示、不可补选 |
| `direct_reference_unresolved` / `search_incomplete` / `unmatched` | worker 缺口说明，语义不变 | 保持原有兜底 |

`not_selected` 现在只在确实存在 `ready` 候选时出现，不再用于「有命中但都不可补选」的情况。`interface_unavailable` 收窄为「已选中的命中接口不可用」，与 `unbound` 分开。

### 2.2 候选列表

`MatchReportAction.candidates` 从「可补选接口」扩展为「解释该动作未覆盖的候选」，逐项带 `status`、`selected`、`recordVersion`、`matchedRecordVersion`：

- `ready`：命中、证据充分、定义未漂移、不在选集/排除列表 → 可补选。
- `drifted`：命中但定义已更新 → 可补选（使用当前定义），行内标注「定义已更新 v匹配版本 → v当前版本」。
- `needs_choice`：worker 评估过但被证据充分规则过滤的 `semantic`/`possible` 评估 → 可补选；若已在选集则带 `selected`，界面显示「已在配置选集，未计入覆盖」而不再提供补选。
- `unbound`：命中或评估过但当前项目读不到该接口 → 只展示名称、方法、路径、仓库，不提供补选。

过滤规则：

- `fit=conflict` 的评估仍不进入候选；
- `fit=semantic/possible` 但所有字段差异都是 `conflicts` 的评估也不进入候选（证据全部反对，没有可权衡项）；
- 已在排除列表的接口不进入候选；
- 每个动作最多 8 条，排序为 `ready` → `drifted` → `needs_choice` → `unbound`，同状态内未选中的排在已选中的前面，再按 `fit` 与标识排序。

`reasonDetail` 里「另有 N 条候选评估证据不足」的 N 只统计响应实际带回的 `status=needs_choice` 候选，因此文案条数、列表条数与用户可操作项始终一致。

## 3. 后端改动（3 个文件，只读投影）

- `schemas/api_interface_config.py`：`MatchReportCandidate` 增加 `status`、`selected`、`record_version`、`matched_record_version`；新增 `MatchReportCandidateStatus`。
- `domain/api_interface_config.py`：抽出 `_report_candidate`、`_report_hits`，重写 `_report_reason`（新原因 + 计数口径），候选构造纳入被过滤评估并按 `status` 排序截断。
- `services/api_interface_config.py`：`configuration_match_report` 读取摘要的接口集合从「命中角色」扩到「命中角色 + 评估提到的接口」，让评估候选能判断是否仍绑定当前项目、并带出当前版本。

没有新增 repository 查询、没有改表结构、没有改写入路径或匹配 worker。

## 4. 前端改动

- `interfaceConfig.api.ts`：`MatchReportCandidate` 增加 `status`、`selected`、`recordVersion`、`matchedRecordVersion`。
- `InterfaceConfigMatchSummary.tsx`：原因标签新增「定义已更新」「未绑定仓库」；未覆盖行按候选状态逐条展示——漂移候选显示两个版本并可补选，证据不足候选带「证据不足 · 语义匹配／可能匹配」标记，已选中的标注且不给补选按钮，未绑定候选只显示接口信息和仓库；空候选时才显示「没有可补选的接口」/「比较范围不完整，没有可直接补选的接口」。
- 补选仍走 `addInterfaceIds`：只进配置选集，不自动编入场景，派生或更新候选，不改当前采用。

## 5. 真实数据复核（只读）

对 DFMR「对接DFMR」（需求 `9ba11e14…`，采用候选 `7720b70a29574…`，匹配尝试 `f525638f…`）只读重算 `matchReport`，未写入共享库：

- 8 个未覆盖动作中 4 个带被过滤的评估，修复前 2 个只给了计数、2 个完全不可见；修复后：
  - `A4-1`：2 条 `needs_choice`（`0626e649`、`6dc37659`，均为 `possible`，都已在选集）→ 显示为「已在配置选集，未计入覆盖」，计数 2 与列表一致；
  - `A5-3`：2 条（`18264093` 未选中可补选、`58e32013` 已选中）→ 未选中的排在前面并可补选；
  - `A5-8`：1 条（`b2cf295e`，未选中可补选）；
  - `A3-3`：3 条评估都是 `fit=conflict`，仍不展示（证据反对），其 `reasonDetail` 不含计数，因此不存在「说有 N 条却看不到」的落差。
- 该冻结匹配里的命中接口都与当前定义一致（`recordVersion=1`、摘要一致），所以真实数据没有触发 `version_drift`/`unbound`；这两条路径由单元测试用漂移摘要与缺失摘要构造覆盖。

## 6. 已知边界

- `unbound` 与「接口已删除」在投影层不区分：服务只按当前项目是否能读到该接口判断，文案写「未绑定到当前仓库或已从接口库移除」。要区分需要在 repository 增加一次跨项目存在性读取，本轮按边界不加。
- `fit=conflict` 或全部字段冲突的评估仍不出现在候选里；它们不是「需要人工判断」，而是证据反对。
- 每动作 8 条候选上限不变；计数只覆盖响应实际带回的 `needs_choice`，被截断的候选不会出现在文案里，也不会造成「说有但看不到」。
- 结论条仍是只读投影：补选只改配置选集，不会自动编入场景。

## 7. 验证

- 后端定向：`pytest tests/test_api_interface_config_report.py` → 16 passed（新增漂移、未绑定、证据不足列表与计数口径、候选排序四组用例）；`pytest tests/test_generation_candidate_workflow_e2e_api.py tests/test_api_interface_config_report.py -m "not mysql and not live"` → 130 passed、43 deselected；`python scripts/check.py --static-only` → ruff／format／mypy 通过（650 文件）。
- 前端定向：`InterfaceConfigWorkspace.test.tsx` → 56 passed（新增漂移接口双版本可见并可补选、证据不足候选列表与已选中标记、未绑定候选不可补选三组用例）。
- 前端全量：Node 22.23.1 下 `npm run verify`（type-check、eslint、size/theme/CSS/boundary/tailwind/bundle 预算、vitest 全量、体积预算）。
- 未启动 dev server 做浏览器视觉复测；本轮以组件测试、契约测试与 DFMR 只读数据复核为证据。

## 8. 变更范围

- 后端：`apps/control-plane/src/testing_agent/{schemas,domain,services}/api_interface_config.py`、`apps/control-plane/tests/test_api_interface_config_report.py`。
- 前端：`apps/studio/src/features/ai-testing/api/interfaceConfig.api.ts`、`apps/studio/src/features/ai-testing/components/InterfaceConfigMatchSummary.tsx`、`apps/studio/src/features/ai-testing/components/InterfaceConfigWorkspace.test.tsx`。
- 文档：`docs/control-plane/api-interface-config-contract.md`、`docs/studio/UI-GUIDELINES.md`、本记录。
