# 2026-12-10 接口配置「纯接口捕获」极简清单前端实施记录

- 日期：2026-12-10
- 状态：已完成自检，待合并与评审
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
