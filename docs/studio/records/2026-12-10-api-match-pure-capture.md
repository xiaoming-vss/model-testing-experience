# 2026-12-10 接口配置「纯接口捕获」极简清单前端实施记录

- 日期：2026-12-10
- 状态：首轮独立评审问题已修复，待复审
- 负责人：Studio 维护者
- 来源：事项 50 阶段 1B（以阶段 1A 契约 `dev` `dd2e712a` 及用户确认的纯接口捕获视觉基线为准）
- 关联：[界面规范](../UI-GUIDELINES.md#接口配置提取) · [接口配置契约](../../control-plane/api-interface-config-contract.md) · [ADR 0049](../../control-plane/adr/0049-unified-api-interface-configuration.md) · [2026-12-09 接口配置工作台改版实施记录](2026-12-09-interface-config-redesign.md)（接口配置前端视图被本记录取代）

## 交付

- **双栏壳层与极简「已捕获接口清单」**：在真实需求详情页与 `RequirementGenerationPanorama` 双栏结构（MTX 原生 12px 单外框 + 面包屑「需求列表 › 需求名 › 接口配置」+ 右侧 304px 阶段侧边栏 + 30×68 折叠手柄 + 底部粘性「重新匹配 + 采用并生成接口用例」分体主按钮）内承载纯接口捕获清单；顶部汇总自动捕获数、手动添加数与共已选接口数。
- **彻底移除重概念与死代码**：删除原依赖图画布、场景清单、连线编辑与检查器、动作覆盖率进度条、未覆盖原因三页签及生成前检查（`ApiDependency*`、`ApiScenarioCollection`、`InterfaceConfigMatchSummary`、`InterfaceConfigPreflight`、`InterfaceConfigWorkbench`、`InterfaceConfigSelection`、`dependencyGraph.ts`、`apiDependency.contract.ts`、`useDependencyFieldDraft`、`useScenarioCurrentGuard`、`useInterfaceSelectionGuard` 及关联样式与测试共 19 个文件），不再渲染依赖图、场景、覆盖率或场景缺口。
- **已捕获接口清单与证据交互**：新增 `InterfaceCaptureList`、`InterfaceLibraryPickerModal`、`InterfaceCaptureStatusViews`、`InterfaceConfigSidebar` 与 `useCaptureActivity`。列表支持搜索以及来源（全部 / 自动捕获 / 手动添加）、HTTP Method、所属模块/仓库筛选；每行展示 Method 色标、接口名称与路径、所属仓库/模块、来源标签（蓝底「自动捕获」/ 绿底「手动添加」）、冻结的一句话 `matchReason`；存在非空 `matchEvidence`（`{sourceBlockId, locator, quote}`，正文最长 800 字符）时可点击展开只读原文摘引，历史/手动行缺省时不渲染多余空块。
- **手动添加、移出与并发守卫**：保留醒目的「+ 从接口库手动添加」多选弹窗（已选接口标记「已在清单」且禁用防重复，即时写入）；行尾「移出」确认后即时写入并弹出「撤销补回」提示条，沿用候选标识、版本令牌、并发冲突重核与原请求重放守卫；写后统一重读候选详情。
- **完整边界态与契约兼容**：
  - 正常捕获态与历史旧候选（含或不含 `graph` / `validation` / `matchReport`）统一按干净接口清单渲染；
  - 匹配进行中复用现有 `attempts/latest` 与 `attempts/{attemptId}` 读取路径呈现真实状态观测记录，不生成伪日志；
  - 零命中态（`status=succeeded` 且 `interfaceIds=[]`，含可用 `candidateId`）允许直接从接口库手动补选，空选集时禁用采用（对齐服务端 `empty_interface_selection` 守卫），同时兼容旧版无 `candidateId` 的 `empty` 尝试；
  - 匹配失败态展示清晰错误与一键重试（携带 `retryAttemptId`）；`partial_catalog`、`direct_reference_unresolved` 尝试警告以清单范围与人工补选文案呈现；
  - 「采用并生成接口用例」/「仅采用当前配置」沿用既有 `adopt` / `continueAfter` 与 `continuation` 精确重试路径。
- **900px 窄屏断点修复**：修复 `tailwind.css` 中 `--breakpoint-narrow`（`900.01px` -> `900.5px`）在 Chromium 中于精确 `900px` 视口被截断导致 `max-narrow` 未命中、与 `@media (max-width: 900px)` 失配从而使左侧工作区塌陷的问题，并统一 `RequirementGenerationPanorama` 窄屏容器类名至 `max-narrow`。

## 验证

- **全量前端校验（2026-12-10）**：在 Node `v22.23.1` 与锁定依赖下于 `apps/studio` 执行 `VITEST_MAX_WORKERS=2 npm run verify`，退出码 `0`。`type-check`、`eslint`、`check:size`、`check:theme`、`check:css:all`、`check:boundaries`（3/3 Node 校验用例通过）、`check:tailwind`、`build`、`check:bundle` 全部通过；Vitest **238 个测试文件全部通过，1405 个用例通过，0 个失败**（其中 `InterfaceConfigWorkspace.test.tsx` 覆盖 13 条核心交互、边界态、并发/重放与历史候选兼容用例，`useInterfaceConfig.test.ts` 覆盖 5 条用例）。
- **Chromium 真实渲染与深浅主题自检（2026-12-10）**：使用隔离 DFMR 模拟响应运行打包后的真实 Studio 前端，在无头 Chromium 检查 7 组场景（`1440×900` 深/浅、`900×900` 深/浅、匹配进行中、零命中空态、匹配失败态）：
  - `1440×900` 深/浅双主题：主区 `1100×816`、右侧阶段栏 `304×816`、折叠手柄 `30×68`，清单、来源色标、展开原文引文与底部粘性分体采用按钮完整呈现，未渲染依赖图；
  - `900×900` 深/浅双主题：平滑切换为上下堆叠布局（主区 `868×733`、阶段栏 `868×583`、折叠手柄 `68×30`），无宽度塌陷或裁切；
  - 匹配进行中、零命中空态与匹配失败态均按预期渲染；
  - 全部 7 组场景均为 **0 `console.error`、0 Drawer 弃用告警、0 横向溢出**（`docScrollWidth === innerWidth`）。
- 浏览器验证使用隔离模拟响应夹具，真实控制面持久化、并发与采用续跑由后端阶段 1A 契约及既有守卫承担。

## 独立评审修复（ctx_f0748f0aeb31）

- **手动补选弹窗锁定版本与重放**：`InterfaceConfigWorkspace.tsx` 打开补选弹窗时锁定当时的 `requirementId`、`viewKey`、候选 ID、`expectedCandidateToken`、`expectedAttemptId` 与 `existingInterfaceIds`；期间发生候选切换、当前采用变更或外部刷新时，弹窗提示版本变化并禁用提交，`useConfigWorkspace.save` 亦同步拦截，防止误写到新候选。网络超时或 5xx 导致结果不明时，弹窗与侧栏均保留原请求体与 `requestId`，通过「重试上次请求」精确重放，写回执后才关闭并清空勾选。
- **诚实移出后果与无损恢复边界**：核查后端契约（`apps/control-plane/src/testing_agent/routers/requirements.py`、`services/api_interface_config.py`、`domain/api_interface_config.py`）确认现有接口仅提供 `POST /candidates`、`PATCH /candidates/{candidateId}` 与 `POST /candidates/{candidateId}/derive`，无尝试回滚或无损撤销接口；`InterfaceConfigSelection.apply()` 在移出后删除 `match_reasons`、重加 ID 时强制置 `source="manual"`（导致 `_configuration_match_evidence()` 不再投影 `matchEvidence`），且含旧图候选会由 `freeze_graph_edit()` 清理关联步骤与连线。据此改造：
  - 从已采用或冻结候选移出（`derive`）时，原版本完好保留，移出后提示提供「返回原版本」无损切回；
  - 仅在可编辑且无旧版关联图的候选上移出「手动添加且可用」接口时，提供锁定写后 `candidateToken`/`currentAttemptId` 的「撤销移出」；
  - 可编辑候选移出自动捕获项或含旧图历史候选时，确认弹窗如实提示无法无损恢复自动来源/理由/原文引文或旧步骤连线，移出后不标作「撤销」，仅在接口可用时提供明确标注的「重新手动添加」（同样受写后版本令牌保护）。
  - 需协调方定夺：若产品要求对可编辑候选的自动捕获项支持真正无损「撤销移出」，需后端后续补充尝试恢复或保留自动依据/引文的专用契约，本期不扩展后端。
- **关窗重开重放与跨版本撤销守卫**：`useInterfaceConfigAside.ts` 将在途移出上下文存入与 `pending` 同生命周期的 TanStack Query 缓存（`configRemovalAttemptKey`），不再依赖组件卸载即丢失的本地 `attempted` 状态；关窗重开后点击「重试上次请求」可按原请求精确重放并恢复对应提示；移出后回执携带 `candidateToken`/`currentAttemptId`，若候选版本发生外部漂移或切换，立即禁用撤销/重新添加，避免跨候选或跨版本误写。
- **活文档与断点收敛**：更新现行规范 [UI-GUIDELINES.md](../UI-GUIDELINES.md#接口配置提取) 移除已废弃的依赖图/场景/生成前检查组件说明；`tailwind.css` 仅保留 Chromium 900px 修复所需的 `--breakpoint-narrow: 900.5px`，将 `--breakpoint-narrow-md` 与 `--breakpoint-narrow-sm` 收敛回原值 `1000.01px` / `760.01px`。
- **「逐批日志」与「模块筛选」契约核查结论**：
  - 逐批日志：`apps/ai-worker/src/testing_agent_ai_worker/tasks/api_interface_match/capture.py` 仅将 `batch_index/batch_count` 写入 Worker 日志；`apps/control-plane/src/testing_agent/services/stage_storage/worker_service.py` 与 `worker_events.py` 的 `apply_auxiliary_progress()` 不落盘详细进度载荷（传空 `{}`）；控制面除 Bug 活动外无需求/任务活动流接口，接口配置仅暴露 `GET /attempts/latest` 与 `GET /attempts/{attemptId}`（`attemptId,status,candidateId,errorCode,errorMessage,warnings`）。前端严格不伪造批次事件，如实标注为「捕获尝试状态记录」。
  - 模块筛选：`api_interfaces` 表（`models/api_interface.py`、`schemas/api_interface.py`）无 `module` 列，接口归属为 `softwareRepositoryId`/`softwareRepositoryName`，接口库分组使用 `tags_json` 首个标签；`InterfaceConfigItem`（`schemas/api_interface_config.py`）仅投影 `softwareRepositoryId`/`softwareRepositoryName` 而不投影 `tags`。前端已将筛选器与列头明确标注为「所属仓库 / 全部仓库」，如实反映当前契约字段。
- **回归与复验（2026-12-10）**：
  - `InterfaceConfigWorkspace.test.tsx` 新增 5 条回归用例（共 18 条），覆盖补选弹窗版本锁定与外部刷新/切换拦截、不确定手动添加原请求重放、自动项与旧图移出如实警告且无误导性撤销、采用版派生移出「返回原版本」、关窗重开不确定移出重放与版本漂移阻断撤销；
  - Node `v22.23.1` 执行 `VITEST_MAX_WORKERS=2 npm run verify` 退出码 `0`：**238 个测试文件全部通过，1410 个用例通过，0 个失败**；
  - 隔离 DFMR 夹具在无头 Chromium 复验 8 组场景（`1440×900` 深/浅、`900×900` 深/浅、匹配进行中、零命中空态、匹配失败态、含旧 `graph/validation/matchReport` 历史候选）：全部 **0 `console.error`、0 Drawer 弃用告警、0 横向溢出**（`1440×900` 主区 `1100×816` / 侧栏 `304×816` / 手柄 `30×68`；`900×900` 主区 `868×733` / 侧栏 `868×583` / 手柄 `68×30`）。本地复查产物（验证日志、8 张截图、`metrics.json` 与夹具脚本）保留于子工作区忽略目录 `.scratch/step1-match-studio-verify/`（本地工作副本，不提交亦不作为长期证据）。说明：未在浏览器中连调真实控制面与真实模型执行，亦未实测 `<760px` 手机视口。
