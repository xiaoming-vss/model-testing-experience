# 事项 48 批次 2 Studio P2 整改实施记录

- 日期：2026-12-10
- 状态：已实施
- 负责人：Studio 维护者
- 来源：事项 48 批次 2 的 7 项 Studio 前端 P2 整改（FE-8 ~ FE-14），基线为本地 `dev` 提交 `a30e4763`
- 关联：[Studio 领域上下文](../CONTEXT.md) · [前端结构与代码规范](../STRUCTURE.md) · [批次 1A 实施记录](2026-12-09-audit-batch1-studio-p1.md) · [接口配置工作台改版记录](2026-12-09-interface-config-redesign.md) · [Studio 验证命令](../../commands.md#studio)

## 整改与回归

| 编号 | 实施 | 回归覆盖 |
| --- | --- | --- |
| FE-8 | 将接口库详情的保存/删除变更抽离至 `useInterfaceDetailMutations.ts`，提交时固定路由键、项目 ID、编辑会话号与编辑版本；回执先按提交项目与返回 ID 写入 `['apiInterface', projectId, interfaceId]` 缓存并刷新列表/仓库，仅在当前路由与编辑会话仍匹配且无更新本地修改时回写编辑器，并按路由隔离 `isSaving` 与 `selectedInterfaceId`。 | `InterfaceDetailPage.test.tsx` 新增 3 条异步切换回归：保存 A 后切到 B 并编辑 B、同接口保存期间继续输入、新建接口提交后切到已有接口；验证迟到回执仅更新目标缓存，不覆盖当前编辑器或误跳转。 |
| FE-9 | `useBugZentaoStatus.ts` 将提示去重/活动刷新（`seen`）与续同步状态完全拆分为独立 effect，续同步提交失败后保留原 `requestId` 与 `sessionStorage` 持久化记录并暴露 `followUpPending` / `followUpRetry` / `retryFollowUp`；`BugZentaoPushPanel.tsx` 渲染显式重试提示与「重试继续同步」按钮，若轮询发现服务端已接受新同步任务则自动清理状态与持久化项。 | `BugZentaoPushPanel.worker.test.tsx` 新增 2 条回归：字段更新成功后首次续同步失败展示错误并支持按原 `requestId` 显式重试且不重复提示、不自动死循环；轮询发现同步任务已被服务端接受后自动清理失败提示与 `sessionStorage`。 |
| FE-10 | 消除 Bug 列表与详情并行维护两套编辑视图的分叉：`useBugList.ts` 点击编辑统一跳转 `/bugs/:bugId?edit=1`，移除 `BugListPage.tsx` 的独立编辑弹窗与 `editBug` 状态；`useBugDetail.ts` / `BugDetailPage.tsx` 解析 `?edit=1` 直达 `BugInlineEditor`（支持既有附件删除与未保存离开保护）并在退出编辑时以 `replace: true` 清理查询参数；`BugFormModal.tsx` 收敛为纯新建弹窗。 | 更新 `BugListPage.test.tsx` 验证列表编辑跳转 `/bugs/bug-1?edit=1` 且不再打开旧编辑弹窗；`BugDetailPage.test.tsx` 新增 2 条回归验证 `?edit=1` 直达页内编辑、删除既有附件后保存并清理查询参数，以及只读成员访问 `?edit=1` 保持只读。 |
| FE-11 | `UiStepEditor.tsx` 收紧 `selectedStepIndex: number` 必填，移除不可达的折叠列表、拖拽排序、步骤摘要、字段说明与旧开关底栏分支，同步删除 `useUiTestSuiteCasePage.tsx`、`UiStepConfigPanel.tsx`、`UiSuiteCaseFlowPanel.tsx`、`UiSuiteCaseWorkspace.tsx` 中的折叠/拖拽状态、`uiTestCaseEditor.ts` 的 `moveExpandedStepIndex` 以及 `ui-suite.module.css` 中不可达的 `.ui-test-case-step-field-note` 规则；保留非选中步骤 `noStyle` 隐藏字段注册与全步骤校验。 | 新增 `UiStepEditor.test.tsx`（3 条用例）：验证仅选中步骤挂载控件且无折叠/拖拽/摘要 DOM；非选中步骤缺失必填字段时提交表单仍触发全步骤校验；切换步骤后保留隐藏步骤输入。 |
| FE-12 | 复核事项 47 合入后的 `InterfaceConfigMatchSummary.tsx` 与 `useInterfaceConfigAside.ts`：确认单接口覆盖动作的跨场景定位与「接口依据」接口级入口原语义已覆盖，并补齐多接口覆盖动作（`target === 'action'`）在目标场景优先按任一覆盖接口匹配步骤的边缘漏点，避免跳回首个场景。 | `InterfaceConfigWorkspace.test.tsx` 新增跨两场景复用同接口回归：验证动作级定位与覆盖动作接口胶囊均切到所属场景并定位目标步骤、「接口依据」接口级入口保留原首个引用场景语义，以及多接口覆盖动作优先停留在所属场景。 |
| FE-13 | 抽取 `shared/hooks/useYamlCaseImport.ts`（含 `buildYamlImportPayload` 纯函数）统一管理 YAML 导入弹窗开关、模式、文件/文本输入、目标切换与空闲关闭复位、后缀与非空校验及 `File` 包装；`useApiCaseImport.ts` 与 `useUiTestSuiteCasePage.tsx` 复用该 hook 并各自保留上传接口、提示文案与查询刷新，清理两处不再使用的 `detailView.ts` 重导出。 | 新增 `useYamlCaseImport.test.tsx`（5 条用例）覆盖上传/编辑模式校验、`File` 构造、成功复位与回调、提交中禁止关闭、失败保留输入、切换目标复位与空目标守卫；同时跑通 API/UI 详情页既有回归。 |
| FE-14 | 全仓核实 0 引用后删除 `shared/utils/surfaceClasses.ts` 的 `tableFooterCompactClass`、`historicalCaseVerificationClasses.ts` 的 `DECISION_PILL` 与 `useApiCollectionDetailPage.ts` 的 `selectedCaseCount`，并同步收紧 `scripts/size-budget.json` 中 4 个缩短文件的体积基线。 | `npm run verify` 的 `type-check`、`lint`、`check:size`、`build` 与全部 Vitest 回归验证无任何残留引用。 |

## 验证范围

- 初次实施验证（提交 `a820b52b`）：在独立工作区使用 Node `v22.23.1` 执行 `npm ci` 与 `VITEST_MAX_WORKERS=2 npm run verify`，退出码 0，Vitest 通过 239 个测试文件、1,428 个测试用例，0 失败。
- 首轮 Codex 评审整改复验：使用 Node `v22.23.1` 执行 `VITEST_MAX_WORKERS=2 npm run verify`，退出码为 0：
  - `type-check`、`lint`（0 错误 0 警告）、`check:size`（63 文件，收紧 `useInterfaceDetailPage.ts`、`UiStepEditor.tsx`、`useUiTestSuiteCasePage.tsx` 基线）、`check:theme`（59 CSS / 650 TS/TSX）、`check:css:all`、`check:boundaries`（3/3 节点检查通过）、`check:tailwind`、`build`（4,579 模块）、`check:bundle` 全部通过。
  - Vitest 全部通过：**240 个测试文件、1,436 个测试用例，0 失败**（较初次提交新增 1 个测试文件、净增 8 个用例）。
- 本批聚焦前端状态、表单与结构收敛，真实控制面联调与浏览器视觉验收未执行。

## 首轮独立评审整改（基于 `a820b52b`）

| 评审项 | 修正 | 回归覆盖 |
| --- | --- | --- |
| 1. P1 FE-8 离线排队切换污染 | `useInterfaceDetailMutations.ts` 将保存/删除改为接收不可变 `SaveInterfaceVariables` / `DeleteInterfaceVariables`（点击或确认时冻结操作类型、项目、接口或仓库 ID、路由键、会话号、编辑版本与 payload），`mutationFn` 仅消费 `variables`；新增 `onMutate`/`onSettled` 跟踪排队态，从排队开始即展示当前会话的 `isSaving`。 | `InterfaceDetailPage.test.tsx` 新增离线排队保存与删除后切到已缓存接口 B 再恢复网络的回归，验证写/删均严格命中原接口 A 且 B 状态不受影响。 |
| 2. P2 FE-8 创建中编辑与卸载导航 | `useInterfaceDetailPage.ts` 在卸载时立即将 `activeSessionRef.current.mounted` 置 `false` 并递增 `sessionId`，迟到创建/删除回执不再触发导航；新增 `isCreateLocked = isCreate && isSaving` 与 `editLocked`，并在 `InterfaceEditorCard.tsx` 禁用新建提交期间的表单输入。 | `InterfaceDetailPage.test.tsx` 新增新建提交期间禁用编辑输入及组件卸载后忽略迟到创建/删除导航的回归。 |
| 3. P2 FE-8 保存期间旧 GET 回滚 | `useInterfaceDetailMutations.ts` 在写入保存结果缓存前调用 `await queryClient.cancelQueries({ queryKey: detailKey, exact: true })`，并按 `version` 拒绝更旧响应覆盖缓存；`useInterfaceDetailPage.ts` 记录 `appliedVersion`，拒绝版本号低于已应用值的旧查询快照回写编辑器。 | `InterfaceDetailPage.test.tsx` 新增保存期间旧 GET 延迟返回 v2 时不回滚已保存 v3 缓存与表单内容的回归。 |
| 4. P2 FE-9 无关字段任务覆盖续同步 | `zentaoFollowUp.ts` 增加 `fieldsSucceeded` 持久化标记；`useBugZentaoStatus.ts` 拆分 `classifyFollowUpJob`，仅在服务端进入 `zentao_bug_sync`（原请求幂等确认或实际内容同步）或原字段任务非成功结束时才结算续同步；无关的 `zentao_bug_fields_update` 活动期间保留原 `requestId` 并暂禁重试，结束后可继续按原 `requestId` 显式重试。 | `BugZentaoPushPanel.worker.test.tsx` 新增无关成员纯字段任务覆盖 `activeJob`/`latestJob` 期间禁用重试但保留 `requestId`、结束后成功按原 `requestId` 续同步并结算的回归。 |
| 5. P2 FE-10 取消丢草稿与程序化导航绕过 | `BugInlineEditor.tsx` 监听 `UNSAVED_NAVIGATION_EVENT` 接入 `AppShell.tsx` 程序化导航离开确认，取消按钮复用同一脏草稿离开确认并区分 `onClose` 与 `onSaved`；`useBugDetail.ts` / `BugDetailPage.tsx` 引入 `editSessionId` 与卸载失效，仅关闭发起保存的同一编辑会话。 | 更新/新增 `BugInlineEditor.test.tsx` 与 `BugDetailPage.test.tsx` 覆盖取消脏草稿（含删除附件）确认、`canNavigateAway()` 程序化导航拦截、列表/详情入口及旧编辑会话迟到保存不关闭新会话。 |
| 6. P1 FE-13 离线排队导入与迟到回执 | `useYamlCaseImport.ts` 以不可变 `YamlImportVariables` 冻结提交时的 `targetId`、`file`、`filename`、`importId`、`sessionId`，新增按 `{ targetId, sessionId }` 隔离的 `isImporting`，仅在当前表单会话仍匹配且已挂载时关闭并清空弹窗；`useApiCaseImport.ts` 与 `useUiTestSuiteCasePage.tsx` 改按提交目标刷新对应查询，移除未消费的 mutation 暴露。 | `useYamlCaseImport.test.tsx`、新增 `useApiCaseImport.test.tsx` 及 `UiTestSuiteCasePage.test.tsx` 补齐 API/UI 离线排队切换目标、恢复后上传至原目标、仅刷新原目标查询且不干扰新目标弹窗的回归。 |
| 7. P2 规范及 FE-11 清理零消费残留 | 删除 `stepRowView.ts` 中零生产消费的 `keyword`、`usesOperation`、`pairLocatorAndOperation`、`locatorFieldHint`、`operationFieldHint`、`locatorValueFieldClass`、`operationValueFieldClass`、`summary`、`stepConfig.ts` 中未消费的 `locatorHint`/`operationHint`、`UiStepEditor.tsx` 无样式类名以及 `detailRunView.ts` 零消费导出 `indexUiRunStepResultsByOrder`；同步更新 `stepRowView.test.ts` 与 `detailRunView.test.ts` 删除遗留断言。 | `stepRowView.test.ts`、`stepConfig.test.ts`、`detailRunView.test.ts` 与 `UiStepEditor.test.tsx` 全部通过，隐藏字段注册、全步骤校验与在用展示行为保持完整。 |
