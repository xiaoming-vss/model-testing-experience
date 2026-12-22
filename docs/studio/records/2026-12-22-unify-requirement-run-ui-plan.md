# 需求详情生成运行与继续优化交互统一方案（2026-12-22）

- 状态：已实施
- 负责人：studio maintainers
- 最近复核：2026-12-22
- 适用范围：`apps/studio/src/features/ai-testing/`、`docs/studio/UI-GUIDELINES.md`

## 背景与问题

需求详情（生成全景）中各卡片在点击运行与继续优化时存在明显交互割裂：

1. **运行弹窗分裂**：同一 `CandidateStageWorkspace` 按 `trialAvailable` 分裂为 480px `LlmConnectionSelectModal`（`Radio` 卡片单选、单模型不自动预选、带「去配置」）与 520px 内联 `生成新版本` Modal（`Select` 下拉、单模型自动预选、无「去配置」）。
2. **单模型行为不一致**：「用例图谱」与接口匹配「采用并生成接口用例」在单模型时直接静默直跑；同页面「重新匹配」强制弹窗但不自动预选；有上游阶段会自动预选。
3. **串行弹窗打断**：UI 元素盘点在 3 步向导点「开始生成」后再连弹 LLM 与 GitLab 弹窗；仓库画像、代码风险、性能（选源码仓时）、UI 链优化也会串行弹 GitLab 弹窗。
4. **文案与尺寸缺陷**：「补充指令 / 选填，仅用于本次运行」与「生成要求（选填） / 补充本次生成需要关注的内容」混用；「代码风险分析」和「性能 · AI 审查与修正」因传 `children` 被 `LlmConnectionSelectModal` 撑宽至 840px；「接口配置提取 · 重试提取」展示指令框却丢弃用户输入。
5. **继续优化不一致**：含待确认问题的候选在需求分析走结构化逐题答题器，在功能测试却退化为 `[请填写已确认的信息]` 纯文本模板；模型选项无 `modelId` 时拼出 `· undefined` 且缺少「去配置」；UI 链提交优化会串行弹 GitLab 弹窗。

## 统一目标与交互规范

### 1. 标准执行配置区块（`ExecutionConfigSection` + `useExecutionConfig`）

作为所有运行弹窗、UI 3 步向导第 3 步及继续优化侧栏的唯一共享执行配置组件：

- **使用的模型（必填）**：统一使用 Ant Design `Select` 下拉框，选项文案为 `item.modelId ? `${item.name} · ${item.modelId}` : item.name`。
  - 仅 1 个 active 连接时**自动预选**；多个连接时提示手动选择。
  - 加载中使用 `Select` 自身 `loading` 态；错误态内联提示 +「重试」；0 个可用连接时内联警告 +「去基础服务配置」按钮（关闭弹窗并跳转 `/base-services?tab=llm`）。
- **GitLab 授权（默认隐藏、仅 0 或 ≥2 时内联显示，彻底消灭串行弹窗）**：
  - 支持 `none`、`single`（UI 三阶段、性能场景分析勾选源码仓时）、`by-instance`（仓库画像、代码风险分析）三种模式。
  - **仅有 1 个可用连接（常态）**：后台静默自动解析并带上，**界面不显示 GitLab 选择框**。
  - **0 个可用连接（缺失）**：原位内联黄色提示 +「去基础服务配置」按钮（跳转 `/base-services?tab=gitlab`），禁用提交。
  - **≥ 2 个可用连接（存在歧义）**：原位内联显示 `Select` 下拉框供用户选择（按实例模式标明实例域名），禁用提交直至选完。
- **生成要求（选填，按后端能力按需显示）**：
  - 统一标签 **「生成要求（选填）」**、占位符 **「补充本次生成需要关注的内容」**。
  - 后端不接收指令的动作（仓库画像 · 接口匹配重新匹配、用例图谱、性能 · AI 审查与修正）不渲染该字段。

### 2. 统一运行确认弹窗（`StageRunModal`）

- 统一宽度 **`520px`**、居中、`destroyOnHidden`、`mask={{ closable: false }}`。
- **始终弹窗确认，永不静默直跑**（即使单模型自动预选，用户也能确认输入与模型后再启动）。
- 两段式结构（无上区内容时省略上区与分隔线）：
  - **上区**：上游来源选择 / 性能特有选项 / 紧凑的运行依据摘要或材料校验。
  - **下区**：`<ExecutionConfigSection />`。
- 底部统一 `取消` + `ProjectActionButton action="execute" type="primary"`；不可提交时在左侧展示简短阻塞原因。

### 3. UI 元素盘点 3 步向导收口（`UiGenerationInputsModal`）

- 保持 `880px` 3 步向导：步骤 1「选择源码」→ 步骤 2「测试环境」→ 步骤 3「核对并运行」。
- 步骤 3 上半区保留源码与环境核对摘要 `<dl>`，下半区用分隔线直接嵌入标准 `<ExecutionConfigSection />`（模型 + 按需 GitLab + 生成要求），点击「开始生成」直接派发，消除 3 连弹窗。
- 无论从侧栏「生成新版本」还是上游漂移「基于最新上游生成新候选」进入，统一直接打开该向导，移除 `pendingModel` 反向路径。

### 4. 继续优化统一（`RevisionPanel` / `RevisionSidePanel`）

- 保留右侧 360px 覆盖面板，头部展示当前优化候选编号与「派生新候选」提示。
- **所有存在未解决 `questions / openQuestions` 的阶段**（`requirement_review` 除外，涵盖需求分析与功能测试）统一使用结构化逐题答题器（进度条 + 题号切换 + 上下题 + 折叠「补充其他优化要求」），淘汰旧式 `[请填写已确认的信息]` 纯文本占位模板。
- 底部执行配置区直接复用 `<ExecutionConfigSection showInstruction={false} />`，同步修掉 `· undefined` 拼接、补齐「去基础服务配置」、消除 UI 链串行 GitLab 弹窗。
- 图片附件保持按后端边界：需求分析/功能/API/性能支持上传与粘贴 PNG/JPEG（最多 6 张），UI 链隐藏。

### 5. 全量入口收敛与已知缺陷修复

- 覆盖需求详情内全部运行入口：13 个生成链阶段主运行、全部「采用并生成下一阶段」（含接口匹配「采用并生成接口用例」）、仓库画像（仓库角色 + 接口匹配）、用例图谱、代码风险分析、性能「AI 审查与修正」、接口配置提取恢复页「重试提取」。
- 同步修复：
  1. 代码风险分析、性能「AI 审查与修正」弹窗被撑宽至 840px → 统一 520px。
  2. 接口配置提取「重试提取」透传 `instruction` 到 `interfaceConfigApi.continueExtraction`。
  3. 清理需求详情内旧 `usePersonalLlmChoice` / `usePersonalConnectionChoice` 调用并收紧 `feature-boundary-budget.json` 与 `size-budget.json`。
- 不改动边界：不修改后端 API 契约；测试单模块（`features/test-orders/`）内的 `usePersonalLlmChoice` / `LlmConnectionSelectModal` 保持现状不动。

## 并发实施拆解

| 阶段 / 任务 | 负责范围（严格互斥文件集） | 依赖 |
| --- | --- | --- |
| **T1 · `w1-foundation`** | 新增 `useExecutionConfig.ts`、`ExecutionConfigSection.tsx`、`StageRunModal.tsx` 及完整单元测试 | 无 |
| **T2 · `w2-stage-and-ui`** | 迁移 `CandidateStageWorkspace`、`UiGenerationInputsModal`、`PerfAuditAction`、`RevisionSidePanel`、`functionalRevision` 及对应测试 | T1 |
| **T3 · `w3-profile-and-risk`** | 迁移 `useRequirementRepositoryProfileWorkspace`、`RequirementRepositoryProfileInspector/Dock`、`useRequirementCodeRiskWorkspace`、`RequirementCodeRiskPanel` 及对应测试 | T1 |
| **T4 · `w4-match-extract-relations`** | 迁移 `InterfaceConfigWorkspace`、`useConfigWorkspace`、`useConfigConnectionSession`、`ApiMatchExtractionWorkspace`、`interfaceConfig.api.ts`、`FunctionalCaseRelationsModal`、`RepositoryProfileHubWorkspace`、`GenerationChainModal`、`RequirementGenerationPanorama`、`useRequirementGenerationChain` 及对应测试 | T1 |
| **收口验收（主会话）** | 合并 T2–T4、清理残余可选 props、收紧预算基线、更新 `docs/studio/UI-GUIDELINES.md`、执行 `npm run verify` 与 `python3 scripts/check_docs.py` | T2, T3, T4 |
