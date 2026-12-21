# 对接 DFMR 功能用例生成故障复盘

2026-12-19 只读诊断。下列运行时间均为 12 月 18 日北京时间。上游为材料 6450cedf、范围 9fb14159、测试点 13b6c834（11 个模块、74 个测试点）。两次均未形成最终候选，没有入库。GLM 使用当前采用内容并附加格式要求，DeepSeek 明选相同上游且要求留空。运行时段也不同，这组数据不能用作纯模型性能基准。

## 耗时分解

用 Worker 轮转日志 worker.log.2026-12-18 中的任务与运行编号定位对应工作区，按 Pi 会话头中的工作目录归属核对全部 92 份会话（两次各 46 份），用会话事件时间和模块回执划分阶段。并行请求按墙钟时间统计，秒数取整。

| 阶段 | GLM 5.3 Flash（fe9abbb3） | DeepSeek Flash（d2fcd373） |
|---|---:|---:|
| 启动、提取与复核已有反馈 | 19:19:51–19:25:00，5 分 09 秒 | 21:08:01–21:08:37，36 秒 |
| 筛查历史用例与有效决定是否相容 | 18 分 14 秒 | 2 分 28 秒 |
| 按测试点分块规划 | 16 分 07 秒 | 1 分 02 秒 |
| 匹配历史用例及逐条核查覆盖证据 | 61 分 09 秒 | 4 分 50 秒 |
| 模块生成至 Worker 报错 | 21:00:30–21:06:37，6 分 07 秒 | 21:16:57–21:19:42，2 分 45 秒 |
| 总计 | 106 分 46 秒 | 11 分 41 秒 |

[生成调度](../../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/detailed_batches.py#L248)先等待全库筛查、规划及匹配才发出模块进度。此前 [Studio](../../../apps/studio/src/features/ai-testing/components/CandidateStageWorkspace.tsx#L508) 只显示正在生成。两次各有 163 条历史记录，分 14 批，每批最多 12 条。规划按 48 个测试点切分。随后 [verify_matches](../../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/coverage_inputs.py#L139) 为每个点选出多个候选，分轮交替执行匹配和证据验证，等整轮结束才开始下一轮。156 指测试点和候选用例的配对数。两次分别比对 151、153 对，各有 8 个点找到完整覆盖。前置审查本机并发上限 4，模块生成上限 2。

- 模块启动前 GLM 有 43 份会话、100 个模型响应事件，DeepSeek 有 41 份、61 个。包含工具调用和错误重试。正常 stop 响应的耗时中位数分别为 64.3 和 24.2 秒。GLM 在匹配与证明阶段发生 9 次连接错误、6 次流中断，DeepSeek 此阶段发生 10 次请求超时。错误有重试成功的情况，单次错误不等于任务失败。
- [Pi 配置](../../../apps/ai-worker/src/testing_agent_ai_worker/agent/pi.py#L158)将模型能力和推理等级分别传递。两次前置调用均记录 off，但分别有 91、43 个事件包含 thinking 块。用项目 Pi 1.3.0 的 openai-completions 适配器在 onPayload 截断请求，验证 reasoning=false 时两个服务都没有显式关闭推理字段，仅在声明支持推理并保持等级 off 时发送 thinking.type=disabled。前置正常 stop 响应累计报告约 72.6 万、29.0 万输出 token。不可据此等同计费量，也无法在没有对照实跑时量化关闭推理会节省多少时间。
- GLM 全库筛查 14 批共 38 次用户轮次（含修复），DeepSeek 为 14 次。GLM 有 5 批合计 55 条在初次及两次修复后仍不符合编号约定。5 份最终诊断的 verified 包含编号以外的解释，编号集合不匹配。[筛查逻辑](../../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/historical_proof.py#L25)捕获校验失败后整批返回空，造成可参与匹配的历史范围缩小。[错误映射](../../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/validation.py#L183)将该业务错误也标成 invalid_json。该问题发生在前置筛查，未直接终止最终任务。

## 失败证据

| 运行 | 最终失败模块 | Pi 会话前缀 | 最近一次工具读取后连续 4 次错误 |
|---|---|---|---|
| fe9abbb3-5978-4913-a2bf-5a8b0afbf218 | 采集记录状态展示与筛选 | a77703c3 | Connection error.，每次约 5.02 秒 |
| d2fcd373-1ab3-46ac-9737-b3fe243d39c2 | 阶段门禁流转 | dd75c169 | Request timed out.，每次约 10.49 秒 |

两组错误之间均有约 2、4、8 秒退避，符合 Pi 默认初次请求加 3 次重试。失败请求均未收到可校验正文。没有证据将问题归因于密钥失效、限流、特定网关或模型服务商，也没有触发 Worker 300 秒流空闲或 1800 秒单次运行超时的异常。当前会话只保留 SDK 错误类别，缺少连接阶段、底层异常码和网关请求标识。

[Pi RPC](../../../apps/ai-worker/src/testing_agent_ai_worker/agent/pi.py#L351) 将最终 error 转为 AgentOutputError，丢失两类错误的区别。[输出修复](../../../apps/ai-worker/src/testing_agent_ai_worker/tasks/output_repair.py#L78)对非截断错误直接抛出，[拆批](../../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/batch_recovery.py#L39)只处理截断和目标未分配。[模块调度](../../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/detailed_batches.py#L622)捕获异常后取消其余任务并整体失败。两条失败耗时日志不能算作两个独立故障。离线回放两份终态事件均得到 error、Worker 调用一次、拆批零次。

## 恢复边界与建议

[执行器](../../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/executor.py#L131)绑定任务、尝试、阶段、配置、材料、技能和模型。[校验器](../../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/validation.py#L351)在同一身份下按输入命中缓存后重新校验。GLM 留下 1 批 11 条，DeepSeek 留下 3 批 32 条（9、15、8），都是局部校验产物，不可相加或直接入库。[模块快照](../../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/module_execution.py#L38)只报告状态和计数。页面生成新版本会创建新尝试，控制面 [continuation_retry](../../../apps/control-plane/src/testing_agent/services/generation_dispatch_application.py#L115) 限定在接口提取。缓存有[空闲清理期限](../module-case-generation.md#完整用例自动恢复)，不能视作长期恢复保证。离线运行 tests.unit.tasks.functional_case_generate.test_batch_recovery，12 项通过。

1. 优先区分连接错误、请求超时、响应截断和业务校验失败。记录脱敏错误码、模块、请求耗时、重试次数和提供方请求标识。对已耗尽 SDK 重试的任务保留失败现场，避免无上限叠加重试。
2. 提供同一冻结输入下恢复失败模块的入口，确保幂等、权限与租约校验。先复用已验证批次，仍需完成全局复核和最终校验。切换模型或上游时保持隔离。
3. 在模块生成前报告反馈、历史筛查、规划、匹配与证据复核进度。验证显式关闭推理的实际请求和输出质量。给历史编号加枚举约束，校验失败只重做受影响子集，无法核实则明确报告缺口。

## 优化后离线回放

2026-12-19 使用原会话响应重放，未提交新模型任务。对照版本 54b46ba6。各模型独立回放，不合并不同运行的用例。GLM 从原筛查后保留的 94 条历史用例开始，DeepSeek 从 163 条原始历史用例开始，保留 131 条。两组均固定原规划及历史覆盖审查响应，按请求内容匹配记录，比较全部分组、归属和未覆盖验收条件。计时仅覆盖匹配和独立举证，按原会话时长分别缩短 500 倍和 100 倍模拟等待后折算，包含本机调度误差。

| 模型 | 原调度估算 | 新调度估算 | 优化前后匹配结果摘要（SHA-256 前 16 位） |
|---|---:|---:|---|
| GLM | 3699 秒 | 3419 秒 | e969297509d1fb22 |
| DeepSeek | 293 秒 | 275 秒 | d1c418604286b9e7 |

两组均保留 74 个测试点、8 个历史完整覆盖点，组内结果摘要改动前后一致。匹配及举证调用分别保持 25 次、23 次。提前启动已有完整输入的证据批次，不省略候选或断言。此对照不能评价新模型参数、筛查提示词及新一轮生成质量。

离线回放两次失败会话的终止事件，分别识别为 connection_error 和 request_timeout。在临时目录重放 DeepSeek 的 37 批历史筛查、匹配及举证和 3 批用例，随后注入该次真实超时事件，等待 10 秒自动恢复。第二遍重新验证并命中全部 40 批，未重复调用这 40 批，3 批仍分别为 9、15、8 条。另对 GLM 的 11 条初稿单独校验。上述 4 批共核查 126 条验收条件绑定。失败模块没有可用成功响应，未模拟出完整最终候选。

项目 Pi 1.3.0 离线请求构造显示，使用本次最高档配置时，DeepSeek Flash 请求启用思考并指定 max，GLM 5.3 Flash 请求显式启用思考。未验证真实服务耗时、计费或端到端生成质量。已失败的旧任务不会在部署后自动重新派发。详见[恢复与进度约定](../module-case-generation.md#完整用例自动恢复)。
