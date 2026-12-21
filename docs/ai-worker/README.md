# AI Worker（ai-worker）

[UI 用例三阶段执行协议](../control-plane/ui-three-stage-generation.md)

[API 接口匹配与确认来源](api-interface-match.md)

[UI 生成仓库来源 ADR](../control-plane/adr/0011-ui-generation-repository-source.md)

开发与审查先阅读[通用后端规则](../agents/backend-development.md)和[AI Worker 开发规则](development-rules.md)，保留本项目的运行模型、产物契约和验证入口。

接收平台派发的 AI 测试任务，调用 LLM 生成测试产物并回传。领取需求分析、功能/API/UI 用例生成、代码风险分析、仓库画像、测试报告生成、用例执行顺序图谱八类生成任务，以及单条目图解、API 接口匹配两类辅助任务。

领域术语与任务类型见 [CONTEXT](CONTEXT.md)。任务执行遵循两条设计约定：默认技能按任务从控制面技能库获取并校验；轮询无锁并行，收到 SIGTERM 立即退出。

历史验收见[用例可视化技能独立试跑记录](records/2026-11-14-case-visualization-skill-trial.md)、[完整用例历史覆盖验证](records/2026-11-26-complete-case-history-planning-validation.md)、[接口匹配引用回放](records/2026-12-08-dfmr-match-reference-replay.md)和[自动场景前置链诊断](records/2026-12-08-api-scenario-prerequisite-coverage.md)。

## 运行时与依赖

- Python 3.13（`.python-version`），包管理使用 uv（`uv.lock`），构建后端 hatchling
- Python 依赖：`nanobot-ai==0.3.5`（LLM Agent SDK）、`httpx`、`pydantic`、`pyyaml`、`jsonschema`
- Node 运行时：`@earendil-works/pi-coding-agent==1.3.0`，由 `package.json` / `package-lock.json` 固定
- 一个镜像同时包含两个底座，由 `agent.backend` 在启动时选择；默认不监听端口，设置 `TESTING_AGENT_HEALTH_PORT` 后提供 `/healthz` 探针。Compose 与 K8s 都会注入该变量并用它做健康检查；本地直接启动时不注入

## 执行底座

业务代码只依赖 `agent/` 门面，Nanobot 与 Pi 是同一契约下的两个适配器：

| backend | 实现 | 运行方式 |
| --- | --- | --- |
| `nanobot`（默认） | `agent/nanobot.py` | Python 进程内调用 `nanobot-ai` SDK |
| `pi` | `agent/pi.py` | 每次模型调用启动固定版本 Pi CLI 的 RPC 子进程 |

选择方式、Pi 的会话/超时/进程回收语义和容器验收见 [Pi 后端](pi-backend.md)；收敛决策见 [ADR 0001](adr/0001-unified-agent-backend.md)。两个底座共用的技能下载、阶段检查点、产物校验和控制面协议保持一致；代码风险分析与仓库画像仅支持 Pi。切换前处理在途任务和人工检查点，会话历史不跨底座迁移。

`agent/nanobot.py` 的 `migrate_legacy_sessions` 只把升级前运行卷中的 `temp-configs/sessions` 移到 `sessions`，在启动接收任务前执行；源和目标同时存在时显式失败，不覆盖历史。当所有受支持部署的 Nanobot 运行卷都已是新目录结构，或 Nanobot 后端退役后，可删除该迁移。

## 源码结构

`apps/ai-worker/src/testing_agent_ai_worker/`：

| 路径 | 作用 |
| --- | --- |
| `main.py`、`__main__.py` | 入口：加载配置、校验后端运行时、初始化日志、进入 `run_worker` |
| `agent/` | 后端门面与适配器：`base.py`（契约）、`nanobot.py`、`pi.py`、`prompt.py`、`paths.py`、`config_builder.py` |
| `app/bootstrap.py` | 构建 poller 与 runner，提供 `run_worker` 与 `run_poll_once` |
| `worker/` | `loop.py`、`poller.py`、`runner.py`、`dispatcher.py`、`lifecycle.py`、`outbox.py` |
| `tasks/` | 各任务类型的实现，另有共享 `git_workspace.py` 与 `result_summary.py` |
| `platform/` | 与控制面通信：`http_client.py`、`task_source.py`、`result_sink.py`、`schemas.py`、`errors.py` |
| `config/`、`logging/` | 配置加载与日志设置 |

## 配置

配置文件路径为 `config/worker.toml`（容器内 `/app/config/worker.toml`）。以下环境变量可覆盖运行配置或启用领取能力。

| 环境变量 | 覆盖的配置项 |
| --- | --- |
| `TESTING_AGENT_PLATFORM_BASE_URL` | `platform.base_url` |
| `TESTING_AGENT_WORKER_TOKEN` | `platform.worker_token` |
| `TESTING_AGENT_NANOBOT_RUNTIME_ROOT` | `agent.nanobot.runtime_root` |
| `TESTING_AGENT_PI_RUNTIME_ROOT` | `agent.pi.runtime_root` |
| `TESTING_AGENT_API_MATCH_CAPABILITIES` | 值为 `1` 时在兼容控制面声明匹配及确认来源领取能力，见[启用领取](api-interface-match.md#发布-skill-与启用领取) |

其余配置只能改文件，顶层段为 `[worker]`、`[platform]`、`[agent]`、`[code_risk_analysis]`、`[repository_profile]`、`[ui_generation]`、`[logging]`。`[worker].worker_id` 留空（或只有空白）时，启动时生成 `ai-worker-<主机名>`：Compose 下是容器主机名，K8s 下即 Pod 名。控制面按该 ID 校验任务归属，多个副本必须得到不同的值，不要显式配置成相同的 ID。`[agent]` 结构如下；部署生成时只写入选中的后端子段：

```toml
[agent]
backend = "nanobot"

[agent.nanobot]
runtime_root = "/data/runtime"
stream_idle_timeout_seconds = 300
provider_request_timeout_seconds = 300

[agent.pi]
runtime_root = "/data/runtime"
executable = "pi"
run_timeout_seconds = 1800
api = "openai-completions"
context_window_tokens = 500000
max_output_tokens = 131072
```

Nanobot 后端启动时还会写入 `NANOBOT_STREAM_IDLE_TIMEOUT_S` 与 `NANOBOT_OPENAI_COMPAT_TIMEOUT_S`。

代码风险分析的 git 超时、失败工作区保留时长、diff 预算和仓库上限在 `[code_risk_analysis]` 中配置：

```toml
[code_risk_analysis]
git_timeout_seconds = 300
workspace_retention_hours = 24
max_diff_chars = 1000000
max_repos = 20
```

仓库画像的 git 超时、失败工作区保留时长、仓库上限和输出上限在 `[repository_profile]` 中配置：

```toml
[repository_profile]
git_timeout_seconds = 300
workspace_retention_hours = 24
max_repos = 20
max_output_chars = 100000
```

UI 用例生成的单仓库源码准备在 `[ui_generation]` 中配置；限制按 checkout 后的工作树统计，不含 `.git`：

```toml
[ui_generation]
git_timeout_seconds = 300
workspace_retention_hours = 24
max_repo_size_mb = 500
max_repo_files = 200000
```

## 命令

在 `apps/ai-worker/` 下安装依赖并启动：

```sh
uv sync --locked --group dev
npm ci                                            # Pi 后端需要固定版本 CLI
uv run --locked mtx-ai-worker                     # 启动（后端由配置决定）
```

测试、Ruff 和格式检查命令统一见[命令矩阵](../commands.md#ai-worker)；按变更类型选择的专项入口见[开发规则](development-rules.md#验证入口)。测试使用 `unittest` 编写，因此运行方式不是 pytest；开发依赖组只声明了 ruff。测试数量以命令实际输出为准，不在文档固定数量，避免随用例增长漂移。

## 与控制面的交互

反向轮询 `platform.base_url`，请求头固定 `X-Worker-Token`（旧名 `X-Worker-Key` 已不使用），路径由配置给出，默认为：

`/internal/ai-worker/tasks/claim`、`/snapshot`、`/started`、`/heartbeat`、`/progress`、`/completed`、`/llm-credentials`

领取、快照、进度和完成回传使用 `attemptId` 表示本次派发的阶段尝试；面向客户端的独立任务执行 ID 只在控制面接口以 `runId` 出现。两者不可互换，Worker 不应把执行 ID 当作队列尝试标识。

进度回传只发送当前阶段、阶段状态、配置中间产物和结果摘要；不再发送 `remediation` 或不被持久化的结果正文。完成回传发送状态、结果 YAML、中间产物、结果摘要和错误信息，失败原因通过 `errorMessage` 展示。旧版 Worker 多发的字段由平台按既有反序列化策略忽略。

控制面响应采用“允许扩展”策略：`platform/schemas.py` 的响应基类显式使用 `extra="ignore"`，控制面新增未知字段不会让旧 Worker 校验失败，也不会进入业务对象。该策略只适用于控制面响应；请求体、内部任务载荷和模型产物继续按各自契约严格校验。兼容测试见 `tests/unit/platform/test_schemas.py`。

## 心跳、租约与结果恢复

心跳间隔取配置值与租约一半的较小者。本地租约窗口从续租请求发出的时刻起算，心跳或进度成功都算续租；连续失败达到阈值、窗口到期，或控制面以 `401/403/404/409/410` 拒绝开始、心跳或进度时，租约失效，Worker 停止在下一个进度检查点，不再回传该任务结果；控制面租约回收会把尝试标记为失败。心跳失败记录安全 warning、状态码和连续失败次数，并在剩余租约不足时缩短下一次重试间隔。`started`、心跳和进度请求的超时不超过剩余租约的一半，完成回传不受此限制。

租约失效不会强制中断已进入的模型调用。关闭行为：Ctrl+C（SIGINT）停止领取新任务并等待在途任务完成；SIGTERM 立即终止模型子进程并退出进程。

AI 任务没有停止信号，控制面 `control-state` 对 AI 队列恒为 `stopRequested=false`，因此 Worker 不产生 `canceled`；`TaskStatus.CANCELED` 仅为协议兼容保留，新执行器不得依赖该状态。

完成回传失败时，结果原子写入 `{logging.dir}/result-outbox`（目录权限 0700、文件 0600），不重新调用模型。Worker 启动和后续任务开始前会在租约仍有效时重试；租约已过期的条目保留到 7 天保留期结束前供诊断，但不再投递，避免与新的尝试或已关闭的运行竞争。outbox 保存的就是待完成回传的 `TaskResult`，内容与完成协议一致，不额外记录提示词、凭据或模型调用日志；文件只允许 Worker 运行账号读取。

需求评审和材料整理每次执行都在任务工作区的 `module-runs/source-<随机编号>/` 内下载原文及富文本图片。阶段返回或抛出异常时清理本次副本。进程中断遗留的目录由工作区清理器在 24 小时后检查，仍有活跃进程的目录会保留。会话、检查点和结果回传队列独立保存。

## 默认技能按需获取

Worker 每次执行前按任务类型／阶段从控制面获取默认技能清单，直读 S3 并验证文件大小和 SHA-256。技能恢复到任务独立 workspace 中，不再手工向项目目录放置技能；本期每次重新获取当前内容，不做历史版本或跨运行缓存。项目自定义技能不自动加入任务。

材料整理和功能测试按需加载共享的 `mtx-resolve-adopted-feedback`，用于提取和复核已采用的反馈。功能测试链路依次使用 `mtx-organize-requirement-material`、`mtx-analyze-functional-requirements`、`mtx-generate-traceable-test-points`、按需使用的 `mtx-plan-functional-case-generation`、`mtx-generate-solution-test-cases` 和独立的 `mtx-review-functional-test-cases`。测试点审查与子任务读取同一技能目录中的规则。旧的非 `mtx-` 同名技能及兼容映射已清理，Worker 只加载上述 `mtx-` 内置技能。

平台初始化与更新方式见 [Skill 库维护](../control-plane/skills.md)。缺少默认技能或下载失败时任务报错，不回退旧目录。`code_risk_analysis` 使用 `code-risk-analysis` 默认技能，`repository_profile` 使用 `mtx-repository-profile-analysis` 默认技能。Worker 对模型输出执行有界校验修正。

- [代码分析代码工作区与上下文回执](code-analysis-context.md)
- [仓库画像分析](repository-profile.md)
- [功能测试范围分析](test-scope-analysis.md)
- [功能测试需求分析产物](functional-analysis-output.md)
- [按模块并发生成完整用例](module-case-generation.md)
- [完整用例生成精简与恢复方案](records/2026-12-16-detailed-cases-redesign.md)（设计提案）
- [完整用例 P1 调用量离线对照](records/2026-12-16-detailed-cases-p1.md)
- [完整用例 P2 输入规模及路径完整性离线对照](records/2026-12-16-detailed-cases-p2.md)
- [2026-12-16 完整用例两组真实模型验收](records/2026-12-16-two-sample-live.md)
- [2026-12-16 设备需求失败样本离线复测](records/2026-12-16-criterion-recovery.md)
- [2026-12-16 设备需求复合目标修改后真实复测](records/2026-12-16-device-criterion-live.md)
- [2026-12-16 设备需求规划模块继承离线回放](records/2026-12-16-planning-module-inheritance.md)
- [2026-12-16 设备需求模块继承后真实验收](records/2026-12-16-device-module-live.md)
- [2026-12-16 历史举证和终审离线对照](records/2026-12-16-light-review.md)
- [2026-12-17 设备需求轻量化真实验收](records/2026-12-17-device-light-live.md)
- [2026-12-17 输入精简与证据关联离线对照](records/2026-12-17-input-evidence.md)
- [2026-12-17 设备需求证据关联真实验收](records/2026-12-17-device-evidence-live.md)
- [外部完整用例生成与评审调研](external-case-generation-research.md)（历史调研）
- [S3 任务文件读取](file-storage.md)
- [需求分析两阶段与 JSON 产物设计](requirement-analysis-two-stage-design.md)（实施前设计）
- [ADR 索引](ADR.md)

## API / UI 用例输出自动修正（2026-10-09）

API 的 OpenAPI 配置提取、API 用例 YAML 生成，以及 UI 用例 YAML 生成均支持输出校验失败后的自动修正。每个阶段最多追加 2 次模型调用（含首次最多 3 次），只有验证通过才发布本阶段结果。API 提取结果先校验再传给生成阶段；生成阶段的修正不重复执行已成功的提取。UI 修正复用本次准备好的源码根目录，不重复克隆仓库或下载历史归档。

API 提取校验非空接口映射、snake_case 名称、path/method 与已定义的参数分区；API 用例校验 `cases` 结构、字段类型、排序、名称唯一、方法、请求体、提取及断言规则，按平台导入契约和技能输出约定执行。生成端不查询目标集合已有名称，导入时的数据库冲突仍由控制面处理。UI 沿用既有步骤、关键字、定位器、操作值、比较符和顺序校验。YAML 重复键、非法结构、非 JSON 兼容值不作为有效产物接受。

修正输入包含原始输入和用户要求、上一版输出及校验错误，保持相同任务会话；不通过编造接口、字段、定位器或预期来修复输出。网络、模型服务、鉴权、源码准备、回传错误不触发此循环；模型明确报告长度截断时直接失败。业务执行和真实页面行为仍需后续验收，格式校验不能证明用例业务正确。

修正期间复用 `outputValidation` 摘要上报 `repairAttempt/maxRepairs/status`。API 生成阶段进度保留已验证的提取 JSON；UI 进度保留源码位置，修正失败不发布非法用例。每轮输出和校验错误保存在任务 workspace 的 `diagnostics/` 目录下（API 为 `api-design`、`api-cases`、`api-output`，UI 与需求分析按各自阶段目录），文件权限 0600，不保存模型连接设置或完整提示词。

验证：当时 Worker 全量测试、控制面 API/UI 导入与 Worker 契约 40 项回归通过；API 标准技能样例（含提取和断言规则）、UI 全部支持关键字样例同时通过 Worker 验证器与控制面导入验证。Worker Ruff 与修改范围格式检查通过。未调用真实模型生成或执行 API/UI 用例。

## UI YAML 人工补全

UI 候选生成接受步骤级 `missingFields` 结构化待补项，明确字段、操作、目标、值和原因；对应字段可为 null，其余已知字段仍按关键字规则校验。该候选原文回传而不强制模型修复。用户补齐同一 YAML 后再导入；正式导入/执行门禁由控制面实现和回归测试保证。全部目标排除时允许空列表表示零候选，不能将生成成功当成可执行或测试通过。

### UI YAML 缺口复核

第三阶段先按模块完成原格式、字段和名称顺序硬校验；只有这些确定性错误进入同模块最多两轮自愈。完整合并通过后将草稿保存为诊断目录的 `candidate.yaml`，再逐模块通过独立模型会话提供辅助复核。复核检查 `missingFields` 的可补全性、字段用途和设计目标覆盖，读取原始用例、已审核设计、控件清单、源码与候选 YAML。复核意见不触发 YAML 重生成，也不使生成失败。报告附在 `resultSummaryJson.uiSemanticReview`，不加入用户 YAML，最终仍需人工审核。

每模块复核总时限为 120 秒，报告格式最多修复一次；调用失败、超时、截断或格式仍不合法时标记 `incomplete`，保留草稿并继续交付。取消及权限异常继续传播。报告记录完整 YAML 的 SHA-256 和合并后的用例/步骤位置；控制面发现草稿被修改后展示 `stale`，不将旧报告当作新草稿的结论。报告状态 `completed` 仅指复核完成，不代表没有问题或用例可直接导入。

`assert_visible` / `assert_hidden` / `sleep` 的 `operationValue` 表示等待毫秒数，不可标成缺少业务期望。运行时生成值不能作为执行前待补数据；无法忠实实现的已审核目标必须报告冲突，不以删断言、改预期或人工核对绕过。诊断目录保留每次生成原文和复核报告，验证不修改产物。该检查只收紧新生成流程，历史导入兼容契约不变。

每次第三阶段生成/修复及内部复核均使用新会话。调用输入包含完整的当前模块材料、候选或错误反馈，避免重复会话历史叠加大型 YAML 导致上下文溢出；不依赖历史聊天恢复任务。

需求生成链的新 API 三阶段运行使用快照标记 `apiWorkflowVersion: api_three_stage/1.0`。任务只保存所选接口 ID，运行开始时读取接口库最新定义并校验接口存在；快照向 Worker 提供 `softwareRepositories`、`interfaces` 和需求上下文，不冻结 OpenAPI/Swagger 原文。`interface_extract` 只调用 `mtx-extract-interface-test-config`，输入为选中接口的结构化 JSON（含 base path 拼接后的 `fullPath`、security 和 securitySchemes），结果校验通过后等待审核；`api_design` 读取已审核提取版本调用 `api-case-designer`，每 5 个接口一批，产出 `api_test_design/1.0` 设计 JSON 后等待审核；`generate` 同时读取已审核提取和设计版本调用 `mtx-generate-api-test-case`，每 10 条设计用例一批，逐条落实设计并校验名称、顺序、请求、状态区间断言、设计断言和 patch 效果。每次只获取当前阶段的 Skill；任一批失败则阶段失败，不发布部分结果；历史 API 任务已清理。需求生成链统一使用三阶段协议。

普通接口库来源的 API 设计中，路径参数始终保留。必填缺失和最小正向的可删除字段只来自 `headers/query/json/data`。一条缺失用例只对对应的必填字段执行一次 `remove`。路径参数有明确类型或约束时可通过 `replace` 设计非法值，生成阶段在 `urlTemplate` 中应用替换。部署时按[发布校验](../control-plane/skills.md#api-用例设计技能发布校验)同步同名设计 Skill。

生成阶段重验普通来源的已审核设计时兼容历史必填覆盖。兼容条件为有 1–3 个可删除必填字段、计入必填路径后的旧总数超过 3、已有 1–3 条有效缺失用例，以及冻结设计的 `uncovered` 完整记录所有必填路径和其余未覆盖的可删除必填字段。其他设计及生成对齐校验照常执行。

普通来源最小正向仍以 `remove` 的直接目标判定必填。基线存量缺口可在包含必填 `necessary` 和可选 `memo` 的 `/payload` 对象上复现，整对象删除会连带删除必填子字段并通过普通设计校验。

测试点阶段契约与审查见 [可追溯测试点生成](traceable-test-points.md)。

- [单用例图解任务及质量验收](case-visualization.md)。

[UI 元素盘点](ui-element-collection.md)说明 Playwright MCP 的安装、测试环境配置和任务边界。
