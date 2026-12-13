# API/UI Worker（api-ui-worker）

开发与审查先阅读[通用后端规则](../agents/backend-development.md)和[API/UI Worker 开发规则](development-rules.md)，按变更类型验证调度、协议、浏览器与文件产物。

在单进程内执行 API 与 UI 两类自动化任务：领取控制面派发的任务，用 Playwright 或 HTTP 执行用例，将截图与 Trace ZIP 通过短期签名直传私有 S3，向平台回传稳定文件引用。

依赖场景集合通过 [API 场景执行协议](api-dependency-scenarios.md) 领取和运行。

## 运行时与依赖

- Python 3.12（`.python-version`），包管理使用 uv（`pyproject.toml` + `uv.lock`）；`requirements.txt` 是兼容导出，不作为第二来源，根目录一致性测试会比较两者
- 依赖：`playwright`、`httpx`、`redis`
- 镜像基于 `mcr.microsoft.com/playwright/python:v1.60.0-noble`（Dockerfile 固定 digest），Dockerfile 会断言 Playwright 版本恰为 1.60.0，升级 Playwright 需同步改镜像标签和 digest
- 开发依赖在 `[project.optional-dependencies] dev`，需要 `--extra dev` 才会装入
- Compose 中为该服务设置 `shm_size: 1gb`，浏览器需要足够的共享内存

## 源码结构

`apps/api-ui-worker/src/test_worker/`：

| 路径 | 作用 |
| --- | --- |
| `__main__.py` | 入口与主循环，含 `poll` 与 `once` 两种模式 |
| `ui/` | UI 执行：`case_runner.py`、`suite_runner.py`、`step_sequence.py`、`step_executor.py`、`step_normalizer.py`、`locator.py`、`browser_options.py`、`templates.py` |
| `api/` | API 执行：`case_runner.py`、`collection_runner.py`、`multipart.py`、`http_client.py`、`rule_runtime.py`、`template_runtime.py` |
| `control_plane/client.py`、`control_plane/artifacts.py` | 控制面客户端及 S3 产物上传 |
| `poller/task_poller.py` | 任务轮询 |
| `contracts/types.py` | 任务、快照与结果类型 |
| `contracts/parsing.py` | UI 任务与快照的单一解析入口；只读取声明字段，未知字段忽略 |
| `core/` | `config.py`、`logger.py` |

`src/` 下残留 `mtx_api_ui_worker.egg-info/` 历史打包目录。

## 配置

读取应用根目录的 `config.toml`（容器内挂载为 `/app/config.toml`）。**没有环境变量覆盖机制**，并有测试固化该行为。

```toml
mode = "poll"                 # poll 或 once

[control_plane]               # base_url、worker_token
[worker]                      # id、poll_interval_ms、request_timeout_ms、heartbeat_interval_ms
[ui]                          # artifacts_dir（临时目录）、trace_enabled
[once]                        # snapshot_file，once 模式读取本地快照调试用
```

未配置 `worker.id` 时自动生成 `api-ui-worker-<hostname>-<pid>`。`worker.poll_interval_ms` 默认 3000 毫秒；Compose 从统一配置的 `[api_ui_worker.worker]` 取值，Helm chart 的默认值与之保持一致，未设置时使用应用默认值。`once` 模式使用本地快照文件，便于不依赖控制面调试单个任务。

## 命令

在 `apps/api-ui-worker/` 下安装依赖并启动：

```sh
uv sync --locked --extra dev
uv run --locked playwright install chromium       # Linux 首次可加 --with-deps
uv run --locked mtx-api-ui-worker
```

测试、Ruff 和 mypy 命令统一见[命令矩阵](../commands.md#api-ui-worker)；按变更类型选择的专项入口见[开发规则](development-rules.md#验证入口)。

## 对外接口

Worker 不再监听文件下载端口，9010 截图服务已移除。截图和 Trace 在任务临时目录生成，通过 Worker 令牌向控制面申请签名 POST，再用独立 HTTP 客户端直传 S3；长期 S3 密钥不配置给 Worker。文件核验完成后回传 `/v1/files/{fileId}/download`，前端经过项目权限校验取得短期下载票据。

上传使用线程执行，保持主循环心跳。上传失败导致结果回传失败并保留临时文件供排障，不回退本地 URL；只有平台接受最终结果后才清理本次已上传的临时文件。回传失败只记录 `ReportDeliveryError`，不会把已完成的执行另报为 `error`；控制面租约到期后按既有状态机结束尝试。`once` 离线调试模式没有平台任务归属，产物只作为临时调试数据。


## 与平台的交互

每个 Worker 同时只领取并执行一个任务。UI 和 API 队列交替优先检查；优先队列为空时立即检查另一队列，因此持续 UI 积压不会阻止 API 任务领取。多个 Worker 可分别领取任务以增加执行容量。

领取后按控制面返回的 `leaseSeconds` 建立本地 `time.monotonic` 租约窗口。心跳成功续租。心跳被拒绝或窗口到期时取消在途执行，由控制面租约机制结束尝试。执行器取得调度时复核租约和关闭状态。收到 SIGTERM/SIGINT 时取消在途工作，仍持有租约时回传 `canceled`。

控制面用 `401/403/404/409/410` 表示执行已不属于本 Worker（见 [ADR 0032](../control-plane/adr/0032-replays-are-idempotent-for-the-original-identity.md)）。上报开始、读取快照、读写环境变量、上报步骤进度、心跳和停止检查遇到这些状态都按租约失效处理；`400`/`422` 只说明请求本身有问题。

统一领取与分域领取均声明 `lease-proof-v1`。读取 API/UI 快照时携带领取的 `X-Worker-Id` 和父 `X-Run-Id`，集合和套件也使用父运行 ID。领取响应缺省 `workerId` 时沿用该请求发送的值。有 `leaseProof` 时仅在本次快照请求的 `X-Worker-Lease-Proof` 头中发送。旧服务响应省略证明时继续兼容读取，旧身份无法编码为合法头时沿用无附加身份的读取。已协商的身份格式错误时终止领取处理。快照的传输失败、429、500、502、503 和 504 可在原领取剩余窗口内按原身份重试一次。事件、停止和文件协议沿用原请求格式。详见 [ADR 0053](../control-plane/adr/0053-worker-lease-proof-and-checkpoint-receipt.md)。

快照通过异步客户端读取，完整响应受请求超时和原领取截止约束。读取正文前按 HTTP 状态判定结果。明确拒绝在关闭响应流之前记录为本次领取失租。关闭或失租会取消传输和退避，并在继续回传或轮询前释放快照连接。已发出请求的服务端处理状态以控制面为准。领取、心跳、完成回传及集合/套件条目回传继续在线程中执行。日志仅记录任务标识、状态与必要的运行选项。控制面请求失败时只记录方法、路由、状态码和安全错误码。

控制面响应采用“允许扩展”策略：UI 任务和快照统一经 `contracts/parsing.py` 解析，只读取协议声明的字段，新增未知字段被忽略，不阻断滚动升级；声明字段的缺省值也由该模块集中处理。API 任务和快照原样交给 API 执行器，由执行器读取自己声明的键。请求体和 Worker 回传一律使用 camelCase 键并按固定字段构造，未知字段策略不向请求方向扩散。`tests/test_control_plane_client.py` 覆盖任务、快照和嵌套步骤中的未知字段。

反向轮询控制面的请求均使用 `X-Worker-Token`。

- 统一领取：`/internal/api-worker/tasks/claim-next` 按 API/UI 队列优先级返回下一个任务；控制面不支持时回退到下面的分域领取接口（滚动升级垫片，移除条件见[实时执行](../control-plane/realtime-test-execution.md)）
- UI 任务：`/internal/ui-worker/tasks/claim` 与 `/{task_id}/snapshot`，文件授权与完成为 `/{task_id}/files/uploads`、`/{task_id}/files/{file_id}/complete`；控制面校验 Worker、租约、执行人和项目归属
- API 任务：`/internal/api-worker/tasks/claim` 与 `/{task_id}/snapshot`、`/started`、`/heartbeat`、`/completed`，集合任务另有 `/collection-items/{item_id}/started` 与 `/completed`；multipart 文件使用 `/{task_id}/files/{file_id}?workerId=` 流式下载，客户端校验 `size` / `sha256`，失败按 429/5xx 重试一次、租约失效立即结束

设置 `TEST_WORKER_HEALTH_PORT` 时启动 `GET /healthz`（默认端口 8080，未设置时不监听，便于本地开发）；Kubernetes chart 用它提供存活/就绪探针，Compose 也会注入该变量并配置 HTTP 健康检查。Dockerfile 不声明 `HEALTHCHECK`。

## API multipart 文件

`api/case_runner.py` 遇到 `bodyType=multipart` 时先按 `files` 顺序从控制面下载文件（同一集合运行共享 `file_cache`），校验大小与 SHA-256 后用 `api/multipart.py` 在本地编码请求体；文本字段来自渲染后的 `bodyJson`，文件字段保留原文件名和 Content-Type。请求头中手工设置的 `Content-Type` 会被移除，由编码器写入带 boundary 的值；即使没有文件部件也发送真正的 multipart。空 `fileId`、离线模式或下载/校验失败把当前用例记为 `error`，集合运行按 `continueOnFailure` 决定是否继续。

## API 断言比较符

`api/rule_runtime.py` 按 `orderNo` 执行启用的断言规则，先把来源值字符串化再比较。`exists` 表示来源值存在且非空：缺失字段、`null` 和空字符串不通过，数字 `0` 与布尔 `false` 视为存在；规则中的期望值可留空。`regex` 使用 Python `re.search` 在实际值中匹配，非法表达式记为断言失败并返回 `invalid regex: <表达式>`。其他比较符沿用既有行为。

## UI 环境变量与后置提取

步骤执行前收集 `locatorValue` / `operationValue` 中的 `{{名字}}`，通过
`POST /internal/ui-runs/{runId}/variables:resolve` 一次取回当前值，再按定位类型转义渲染；
同一步骤内不重复请求。`{{baseUrl}}` 取运行环境的 `base_url`。`once` 离线调试模式没有
控制面连接，遇到命名变量会直接报错。

步骤成功后按 `saveTo` 顺序读取页面值，并逐条调用
`POST /internal/ui-runs/{runId}/variables:write` 立即写回环境；读取或写回失败都让步骤
失败，失败结果保留此前已成功的提取项。`source` 支持 `text` / `value` / `attribute` /
`url`，多元素匹配直接失败，`defaultValue` 只在零匹配或空值时生效。私密变量填充的输入框
会加入 Playwright 截图的 `mask`。

步骤结果新增 `usedVariables` 与 `saveResults`，由控制面聚合进运行记录。完整协议见
[UI 环境变量与后置提取](../control-plane/ui-environment-variables.md)。

## UI YAML 待补内容

步骤中的 `missingFields` 是人工编辑草稿标记，不是执行指令。规范化之前检查原始 stepsJson，即使同时提供显式 steps 也不丢弃该标记；显式 UiStepDefinition 的 missing_fields 及直接步骤执行入口同样拒绝待补内容。空数组兼容已补齐文件。控制面在导入和创建运行前执行对应检查。

API/UI 实时通知、停止与临时调试结果的部署和故障处理见 [实时执行](../control-plane/realtime-test-execution.md)。
