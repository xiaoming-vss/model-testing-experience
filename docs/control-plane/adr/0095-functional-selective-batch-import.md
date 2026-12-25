# ADR 0095：完整功能用例选择性分批导入

- 状态：已接受
- 日期：2026-12-25
- 取代：[0069](0069-functional-change-list.md) 的入库前逐条审核状态（`functionReview`）与首次导入后锁定整个候选的规则（部分取代）。
- 被取代：—
- 关联：[需求生成链](../generation-chain.md)、[数据库结构描述](../database-schema.md)、[Studio 界面规范](../../studio/UI-GUIDELINES.md#树图测试点树与完整用例树)
- 消费方：控制面、Studio

## 背景

过去，Studio 只在当前工作台暂存 `functionReview`，多人无法共享审批进度。用户必须把每一项都标为确认或拒绝才能导入。想先导入新增用例、稍后核对修改稿的用户只能先拒绝修改项。首份回执又会锁定整个候选，用户无法回到同一采用版本继续导入。

## 决策

移除功能测试完整用例（`function/detailed_cases`）入库前的「待审核 / 已确认 / 已拒绝」状态。用户每次只选择本批要导入的变更，未选项保留到后续批次。候选本身的采用与拒绝操作不变。

### 按稳定键选择本批变更

预览（`preview-import`，`POST .../current/import-preview`）和提交（`import-current`，`POST .../current/import`）都接收 `selectedFunctionKeys: list[str] | None`。两个请求须选择同一批变更，至少选一项。

- 新增用例用 `new:<idx>`，其中 `idx` 是原始 `cases` 数组从 0 开始的下标。筛选、排序和分批均不重新编号。
- 修改、建议失效和复用用 `history:<caseId>`，其中 `caseId` 是正式用例编号。
- 仅含新增用例的候选可省略该字段，默认选择所有尚未导入的新增用例。存在历史结论时必须显式传入，省略返回 HTTP 400。

### 从回执读取进度并校验预览

`GET .../current` 在 `CurrentStageView` 中返回 `importedFunctionKeys: list[str]`。控制面按 `(requirement_id, kind="function", source_candidate_id)` 汇总所有目标、所有批次的 `ai_generate_imports` 回执，对 `source_snapshot_json.importedKeys` 取并集。旧回执缺少该字段时，只读提取 `functionReview` 中值为 `"confirm"` 的键。旧回执保留原样，新回执只在 `importedKeys` 记录本批导入键，在 `historyActions` 记录历史操作明细。

预览令牌同时绑定本批 `selectedFunctionKeys` 与预览时的 `importedFunctionKeys`。改变勾选后须重新预览。若其他人先提交了另一批，即使两批没有重叠，原预览令牌也会失效。同一请求内重复选键返回 HTTP 400，选中已导入的键返回 HTTP 409。已成功请求的幂等重放仍返回原结果。

每批沿用 [0069](0069-functional-change-list.md) 的四类变更和事务规则。新增按模块入库。控制面按编号锁定选中的历史用例，对照冻结快照复核项目、需求、测试集和正文。修改保留原编号与测试集，建议失效只标记失效，复用只记录引用。令牌失配、快照过期、未解决的同名冲突或写入失败时整批回滚，不影响已成功的批次。

### Studio 交互

图谱工作台保留变更类型筛选和覆盖复核。当前采用版本显示「已导入 X / Y」或「已全部导入」，已导入节点标记「已导入」。用户从侧栏打开「导入正式用例」，在 `CandidateImportModal` 内搜索、筛选并按「模块 → 用例类型 → 用例」三级树勾选。已导入项禁用。未导入的新增（`new`）和复用（`reuse`）默认勾选，修改（`modify`）和建议失效（`invalidate`）会改变已有用例，默认不勾选。每批成功后刷新进度，仍有可导入项时可以再次打开弹窗。
