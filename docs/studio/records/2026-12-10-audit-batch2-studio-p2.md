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
- 首轮 Codex 评审整改复验（提交 `b0384750`）：退出码 0，Vitest 通过 240 个测试文件、1,436 个测试用例，0 失败。
- 第 2 轮 Codex 评审整改复验（提交 `dd976927`）：退出码 0，Vitest 通过 241 个测试文件、1,445 个测试用例，0 失败。
- 第 3 轮 Codex 评审整改复验（提交 `09fab24e`）：退出码 0，Vitest 通过 241 个测试文件、1,452 个测试用例，0 失败。
- 第 4 轮 Codex 评审整改复验（提交 `ca6c6b9b`）：退出码 0，Vitest 通过 241 个测试文件、1,456 个测试用例，0 失败。
- 第 5 轮 Codex 评审整改复验（提交 `4a308032`）：退出码 0，Vitest 通过 241 个测试文件、1,458 个测试用例，0 失败。
- 第 6 轮 Codex 评审整改复验（提交 `39c40502`）：退出码 0，Vitest 通过 241 个测试文件、1,462 个测试用例，0 失败。
- 第 7 轮 Codex 评审整改复验：使用 Node `v22.23.1` 执行 `VITEST_MAX_WORKERS=2 npm run verify`，退出码为 0：
  - `type-check`、`lint`（0 错误 0 警告）、`check:size`（62 文件）、`check:theme`（59 CSS / 651 TS/TSX）、`check:css:all`、`check:boundaries`（3/3 节点检查通过）、`check:tailwind`、`build`（4,580 模块）、`check:bundle` 全部通过。
  - Vitest 全部通过：**241 个测试文件、1,465 个测试用例，0 失败**（较提交 `39c40502` 净增 3 个用例）。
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

## 第 2 轮独立评审整改（基于 `b0384750`）

| 评审项 | 修正 | 回归覆盖 |
| --- | --- | --- |
| 1. P1 FE-8 同接口跨会话重叠写覆盖 | 新增 `features/interface-library/utils/interfaceWriteCoordinator.ts`，以 `QueryClient` 的 `MutationCache`（`useMutationState` + `hasPendingInterfaceWrite`）跨会话及跨卸载按 `(projectId, interfaceId)` 单飞锁定保存与删除，并在 `mutationFn` 内以 `serializeInterfaceWrite` 按 `(QueryClient, projectId:interfaceId)` 串行执行写请求；不同接口互不阻塞。`InterfaceDetailTopbar.tsx` 与 `useInterfaceDetailPage.ts` 在目标忙碌时同步禁用保存/删除并展示各自 loading。 | 新增 `interfaceWriteCoordinator.test.ts`（3 条用例，覆盖同接口尝试反序请求的严格 FIFO 串行、错误后队列恢复、不同接口并行与单调版本工具）；`InterfaceDetailPage.test.tsx` 新增 A→B→A 跨会话单飞、B 并行可写、卸载重挂、离线队列保存与删除回归。 |
| 2. P2 FE-8 GET v4 先于旧 PATCH v3 导致编辑器与版本回滚 | 统一使用 `isNewerOrEqualVersion`、`isStaleVersion` 与 `mergeAppliedVersion`：`useInterfaceDetailMutations.ts` 在 `setQueryData` 取最新确认快照 `confirmedSnapshot`，无新本地编辑时按该快照同步编辑器并单调推进 `appliedVersion`（拒绝旧版本回退）；有新本地编辑时保留本地草稿并单调推进 `appliedVersion` 不回滚。`useInterfaceDetailPage.ts` 共用同一版本判断。 | `InterfaceDetailPage.test.tsx` 新增 2 条回归：GET v4 先于旧 PATCH v3 到达时（无本地新编辑），缓存与编辑器均保持 v4 且后续旧 GET v3 不能回滚；存在本地新编辑时保留草稿且缓存维持 v4。 |
| 3. P2 FE-9 重进丢失重试入口与无关同步失败/取消误清 | `zentaoFollowUp.ts` 持久化 `fieldsSucceeded` 与 `errorMessage`，读取已确认 `fieldsSucceeded` 记录时标记 `started: true` 防止静默循环；`useBugZentaoStatus.ts` 改以 `isContentConfirmedSynced(data, job)` 作为自动结算条件（仅本请求幂等回执 `accepted()` 或内容确实同步完成才清理），重进页面时从持久化记录恢复带原 `requestId` 的可操作重试提示，无关 `zentao_bug_sync` 处于运行中/失败/取消时不清理原记录。 | `BugZentaoPushPanel.worker.test.tsx` 更新活动同步暂禁并在内容真正同步完成后结算的回归，新增 3 条回归覆盖无关字段任务完成后重进恢复原 `requestId` 重试入口，以及无关内容同步 `failed`/`canceled` 后保留记录并可按原 `requestId` 重试。 |

## 第 3 轮独立评审整改（基于 `dd976927`）

| 评审项 | 修正 | 回归覆盖 |
| --- | --- | --- |
| 1. P1 FE-8 等待上一会话写入的新会话改不同字段覆盖 N1→N0 | `interfaceWriteCoordinator.ts` 为写变量补充 `mountId` 并新增 `matchesForeignPendingWrite`，区分同挂载同会话继续编辑与跨会话/跨挂载等待中的同接口写操作；`useInterfaceDetailPage.ts` 与 `useInterfaceDetailMutations.ts` 在 `isForeignWritePending` 期间通过 `editLocked` / `draftLocked` 锁定新会话全部草稿输入，待上一会话确认快照落库并回写表单后再解锁编辑；原会话继续输入与其他接口均不受阻塞。 | `interfaceWriteCoordinator.test.ts` 新增跨会话/跨挂载判定单测；`InterfaceDetailPage.test.tsx` 新增不同字段（N0→N1 后切走/重进/卸载重挂再改路径）回归，验证锁定至 N1 落库后保存路径保留 N1 且接口 B 保持独立可写。 |
| 2. P2 FE-8 旧 GET v3 写回共享缓存影响重开与离线返回 | `interfaceWriteCoordinator.ts` 抽取 `pickNewerInterfaceSnapshot`，同时用于 `useInterfaceDetailMutations.ts` 的 `setQueryData` 与 `useInterfaceDetailPage.ts` 的 `fetchMonotonicInterface`（`useQuery` `queryFn` 提交缓存前与当前缓存择新），阻断旧 GET v3 覆盖共享缓存中的 v4。 | `InterfaceDetailPage.test.tsx` 在 GET v4 先于旧 PATCH v3 回归中补齐后续旧 GET v3 的共享缓存断言，以及离线离开并重开详情后仍展示 v4 的回归断言。 |
| 3. P2 FE-9 旧 F1 续同步迟到成功/失败覆盖新 F2 与旧缓存 | `zentaoFollowUp.ts` 新增 `isFollowUpSuperseded`、`updateFollowUpIfOwned`、`clearFollowUpIfOwned`，按 `(actor, bugId, requestId)` 校验持久化归属；`useBugZentaoStatus.ts` 用 `instanceRef`（`bugId`/`mounted`/`epoch`）与 `canApplyFollowUpOutcome` 严格守卫，卸载旧实例或已被新 `requestId` 取代时绝不删改新确认、不写缓存也不触发 UI/提示。 | `BugZentaoPushPanel.worker.test.tsx` 新增 2 条回归（迟到成功 / 迟到失败），验证卸载旧实例的 F1 迟到后新 F2 的 `sessionStorage`、查询缓存与 UI 均完好无损；同步跑通 `BugZentaoPushPanel.test.tsx`（19/19）。 |
| 4. P2 FE-9 离开时 F1 仍排队、重进遇无关任务误清确认 | `useBugZentaoStatus.ts` 的 `classifyFollowUpState` 在未观察到 `F1` 终态且当前 `activeJob`/`latestJob` 为无关任务时返回 `restore-unverified`，不再误清原 `requestId`、不盲目自动续同步，也不篡改 `fieldsSucceeded`；保留原 `requestId` 并提供待核对的显式重试入口（无关任务活动期间暂禁），仅在内容已确认同步或明确观察到原 `F1` 失败时清理，或观察到原 `F1` 成功时解锁自动续同步。 | `BugZentaoPushPanel.worker.test.tsx` 新增 3 条回归覆盖离开时 F1 仍排队、重进分别遭遇无关字段任务完成、无关内容同步失败及无关内容同步运行后取消，均保留原 `requestId`、不自动提交且支持原 `requestId` 显式重试结算。 |

## 第 4 轮独立评审整改（基于 `09fab24e`）

| 评审项 | 修正 | 回归覆盖 |
| --- | --- | --- |
| 1. P2 FE-8 缓存已确认、mutation 已结束但草稿尚未应用的时间窗 | `interfaceWriteCoordinator.ts` 在 `InterfaceEditSession` 记录 `appliedSnapshot` 并新增 `isConfirmedSnapshotPendingApply`；`useInterfaceDetailPage.ts`、`useInterfaceDetailMutations.ts` 与 `InterfaceDetailTopbar.tsx` 引入 `awaitingSnapshotApply` / `saveLocked` 及同步编辑/保存守卫，在当前会话切实将确认快照应用到 `draft` 前持续锁定所有输入与保存入口，同时保留原会话继续编辑（`dirty=true` 不阻塞）。 | `interfaceWriteCoordinator.test.ts` 新增 `isConfirmedSnapshotPendingApply` 单测；`InterfaceDetailPage.test.tsx` 新增显式隔离缓存确认、mutation settled（含 `isSaving === false` 零在途突变阶段）与草稿应用时机的渲染探针回归，验证过渡渲染均保持 `editLocked` 与 `saveLocked` 且旧句柄同步编辑/保存被忽略。 |
| 2. P2 FE-9 首次字段 POST 离页后才收到 202 导致已确认续同步丢失 | `zentaoFollowUp.ts` 新增按 `(actor, bugId)` 单调递进的 `claimFollowUpConfirmation` 与 `commitConfirmationFollowUp`；`BugZentaoPushPanel.tsx` 在点击确认时通过 `createPushSubmission` + `jobs.beginConfirmation` 冻结 `actor`、`bugId`、`syncAfterFields` 与确认令牌；`useBugZentaoStatus.ts` 的 `accepted` 仅在仍拥有最新令牌时落盘持久化（允许离页后迟到首次 202 落盘），再校验实例存活以阻止旧实例改 UI、提示或写缓存，并防止旧回执覆盖更新确认。 | `BugZentaoPushPanel.worker.test.tsx` 新增 2 条回归：离页后到达首次字段 202 仍持久化原确认且旧实例不写缓存/提示、重进在字段成功后自动续同步；以及旧字段 202 迟到时不覆盖已存在的新确认 F2。 |
| 3. P2 FE-9 未核实字段终态不得解锁「重试继续同步」或写 `fieldsSucceeded` | 对照 `docs/studio/zentao-sync-jobs.md`：将 `useBugZentaoStatus.ts` 拆分为 `followUpRetry`（仅 `fieldsSucceeded === true` 可重试）与只读 `followUpUnverified`（`classifyFollowUpState` 返回 `unverified`），`submitFollowUp` 与 `retryFollowUp` 硬门控要求原字段已明确成功才允许提交；`BugZentaoPushPanel.tsx` 拆出 `ZentaoFollowUpAlerts`，未核实状态仅展示「原字段修改任务结果待核对」只读提示、不提供「重试继续同步」按钮，用户仍可走已有「重试推送到禅道」独立入口。 | 更新 `BugZentaoPushPanel.worker.test.tsx` 的 3 条场景回归（无关字段完成、无关同步失败、无关同步运行后取消），断言不渲染「重试继续同步」、不自动提交、不写 `fieldsSucceeded: true`，且独立「重试推送到禅道」入口正常可用。 |

## 第 5 轮独立评审整改（基于 `ca6c6b9b`）

| 评审项 | 修正 | 回归覆盖 |
| --- | --- | --- |
| P2 FE-9 先重开且 GET 已见原字段终态（轮询已停）后延迟 202 才落盘 | `zentaoFollowUp.ts` 新增按 `(actor, bugId)` 隔离的同页订阅通知 `subscribeFollowUp`，仅在 `commitConfirmationFollowUp` 通过最新令牌与归属校验并完成落盘后触发；`useBugZentaoStatus.ts` 订阅当前 `(actor, bugId)` 递增 `followUpRev` 驱动续同步 effect 醒来，按当前状态继续（终态 `succeeded` 自动提交一次并去重、终态 `unknown`/失败则否决清理且不续同步）；卸载旧实例仍不写 UI/缓存，旧回执仍不覆盖新确认。 | `BugZentaoPushPanel.worker.test.tsx` 新增 2 条回归（`succeeded` / `unknown`）：先离页再重开、GET 已见原字段终态且轮询已停后再放行首次 202，验证 `succeeded` 以原 `requestId` 精准提交一次且再次刷新不重复、`unknown` 清理存储且绝不触发续同步。 |

## 第 6 轮独立评审整改（基于 `4a308032`）

| 评审项 | 修正 | 回归覆盖 |
| --- | --- | --- |
| P2 FE-9 重开先恢复旧失败重试 R1，迟到新确认 F2 202 广播后仍沿用旧 R1 ref | `zentaoFollowUp.ts` 新增 `reconcileFollowUp`（并追踪存储不可用回退键 `unpersistedKeys`），按最新持久化归属记录与本地 `followUp.current` 调和：同一 `(actor, requestId)` 保留本地去重/在途/失败态，`requestId` 变化或存储被新确认清除时切换至最新记录；`useBugZentaoStatus.ts` 在续同步 `useEffect` 与显式重试 `retryFollowUp` 统一通过 `syncFollowUp` 调和并按 `pendingFollowUpRef`（按 `requestId` 隔离在途状态）切换清理过期 R1 UI/在途标志，防止旧 R1 覆盖或阻塞新确认 R2。 | `BugZentaoPushPanel.worker.test.tsx` 新增 4 条回归：已有 R1 时先重开看到 F2 终态 `succeeded` / `unknown` 再放行 202（`succeeded` 仅用 R2 自动续同步一次并去重、`unknown` 清理 R1 与存储且不续同步）；在途 R1 迟到失败不覆盖新确认 R2 且不阻塞 F2 成功后自动续同步；存储已被 R2 替换后点击旧 R1 重试按钮不提交 R1 且对 `unknown` F2 清理退出。 |

## 第 7 轮独立评审整改（基于 `39c40502`）

| 评审项 | 修正 | 回归覆盖 |
| --- | --- | --- |
| 1. P2 FE-9 重开 GET 先见旧终态（轮询已停）后迟到 F2 202 落盘却永久不核对 | `zentaoFollowUp.ts` 新增 `shouldProbeFollowUp`；`useBugZentaoStatus.ts` 通过 `useFollowUpWakeup` 维护按 `(actor, bugId)` 隔离的 `notifiedKeyRef` 与按 `(actor, bugId, requestId)` 去重的 `refetchedFollowUpRef`，当延迟 202 落盘唤醒当前实例且缓存尚不可见新字段 `jobId` 时，仅触发一次 `invalidateQueries({ queryKey: ['bugZentaoPush', bugId], exact: true })` 并在结算后复核；卸载旧实例仍不将 queued 回执写入缓存。 | `BugZentaoPushPanel.worker.test.tsx` 新增 2 条回归：重开 GET 先见旧终态 `fields-old`、延迟 F2 202 落盘后不写旧实例缓存而触发一次针对性重查，先看到服务端 `queued` 恢复轮询再在 F2 成功后按新 `requestId` 续同步一次；服务端仍返回无关任务时仅重查一次并转入待核对、不循环也不续同步。 |
| 2. P2 FE-9 续同步污染共享 `request` ref 导致独立同步误重放 R1 幂等键 | 移除 `useBugZentaoStatus.ts` 中 `submitFollowUp` 对独立提交 `request` ref 的写入与清理，续同步仅直接使用对应持久化 `target.requestId`，卸载或切换 `bugId` 时清空 `request.current`；独立 `submitSync` / `submitFields` 的同操作失败重试幂等语义保持完整。 | `BugZentaoPushPanel.worker.test.tsx` 新增回归：R1 续同步在途期间 F2 终态 `unknown` 清理 R2 后 R1 迟到失败，再经弹窗发起独立内容同步生成全新 `requestId`（不重放 `req-r1`），且该独立同步失败后再次确认仍复用该新键。 |
