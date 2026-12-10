# AI Worker 开发规则

- 状态：现行
- 负责人：ai-worker maintainer
- 最近复核：2026-11-26
- 复核周期：每季度
- 适用范围：`apps/ai-worker/`
- 变更/废弃：按[规范变更检查清单](../agents/domain.md#规范变更检查清单)执行；影响跨项目契约时先记录 ADR 并通知消费方。

开发和审查 `apps/ai-worker/` 前，必须阅读[通用后端规则](../agents/backend-development.md)、[领域上下文](CONTEXT.md)及相关 ADR。本文件补充模型执行与产物回传的要求，源码和命令默认相对该应用目录。

## 模块与运行边界

- 沿用本项目 Python 3.13、独立 `pyproject.toml`、`uv.lock` 及启动入口；不引入控制面 ORM、Web 服务或直接数据库访问。
- `app/` 装配执行依赖，`worker/` 管理轮询、领取、心跳和运行，`tasks/` 管理各类任务，`platform/` 封装控制面协议，`agent/` 负责执行底座门面与适配器。
- 业务模块不得直接导入 Nanobot SDK 或 Pi RPC；新增底座只扩展 `agent/` 适配器，并实现 `agent/base.py` 的契约。底座专属逻辑（凭据文件、会话、进程回收、超时）留在适配器内。
- 新任务类型必须同时更新分派、任务载荷、执行器、结果解析与控制面消费方；不能只在提示词中添加名称就视为支持新任务。
- 调整并发、停止或中断策略时，必须保留独立任务 workspace 和任务关联身份，并验证心跳及结果回传，不套用其他 Worker 的排空期限。关闭语义固定为：SIGINT 停止领取新任务并等待在途任务完成后退出；SIGTERM 立即终止模型子进程并退出进程，不回传结果，在途尝试由控制面按租约回收。

Pi 和 git 子进程不得继承完整 `os.environ`。Pi 使用 `agent/pi.py` 的 `PI_ENV_ALLOWLIST`（PATH、HOME、临时目录、locale、Windows 启动变量）加父进程 `PI_*`，并由代码显式注入 `MTX_PI_API_KEY`、`PI_CODING_AGENT_DIR`、`PI_OFFLINE` 和 `PI_TELEMETRY`；git 使用 `tasks/git_workspace.py` 的 `GIT_ENV_ALLOWLIST` 加显式 askpass 配置和 `GIT_PASSWORD`。Worker Token、GitLab token、云凭据及其他服务秘密不得进入子进程。新增子进程依赖（如代理或自定义 CA）时必须按最小范围显式加入白名单并补秘密标记回归，不能整体回退到父环境。

## 输入 产物与回传

任务通过控制面领取，权限材料按任务协议获取。技能执行前按当前任务或阶段从控制面取得默认技能，验证下载大小与 SHA-256；失败按既有契约报告，不静默退回旧技能或复用其他运行输入。默认技能和项目自定义技能的参与范围以领域规格为准。

模型输出必须经过对应任务的格式、Schema 和业务校验后回传，不能仅凭可解析 JSON/YAML 或模型自述判定成功。需求分析包含提示性需求评审、材料整理、历史需求关联和历史用例核验四个独立阶段：评审报告只供人工判断，不阻断材料整理，也不传给下游；材料整理审核后的结构化 JSON 直接供相关下游任务使用；历史影响线使用独立的历史需求关联和历史用例核验尝试，核验按冻结规则与用例快照分批。其他任务各自保留契约，不能统一替换成一种输出格式。

功能用例编号复用平台分配和修订认回规则，不信任模型生成的同名值。模型调用恢复、阶段重新执行和结果回传重试必须分别定义；回传失败不能自动重新调用模型。运行日志按通用规则记录任务与阶段标识，不记录完整提示词、输入材料、模型输出或凭据。

异常日志与最终失败回传统一使用 `core/errors.py` 的安全摘要：只保留异常类型、文件/行号/函数名和任务标识。可能携带提示词、输入材料、模型输出或凭据的异常，不得使用 `LOGGER.exception`、`exc_info=True` 或直接拼接 `str(exc)`。Pydantic 校验摘要必须关闭输入值（`include_input=False`），只输出字段路径和校验消息；配置加载失败只输出配置路径、字段路径和修复提示，不输出配置值。回归测试使用秘密标记断言日志和回传均不含该标记。

心跳间隔取配置值与租约一半的较小者。本地默认从领取或续租请求发出的 `time.monotonic` 起算窗口。开始、心跳和普通进度的 HTTP 超时最多为剩余租约的一半。完成回传只在发送请求头前检查租约，已经发出的请求使用配置超时。窗口到期、连续心跳失败达到阈值、心跳确认终态，或开始、心跳、进度及受保护读取收到 `401/403/404/409/410` 时结束租约。任务的异步执行入口会取消本轮模型调用，等待 Pi 进程组或 Nanobot SDK 清理，再归还执行槽。迟到的成功响应无法恢复租约。心跳失败记录安全 warning、状态码和连续失败次数。`400/422` 属于请求错误。

领取按 [ADR 0053](../control-plane/adr/0053-worker-lease-proof-and-checkpoint-receipt.md) 独立协商领取证明、检查点回执及心跳 ACK。快照、三类凭据和需求文档票据读取携带原始 V1 身份及领取返回的证明。证明只存在于本次领取的内存中。受保护请求发往配置的控制面源，禁用重定向。对象存储使用独立 HTTP 客户端；日志只允许安全状态码及关联标识。未协商心跳 ACK 的领取沿用 204 协议，协商后的续租只接受身份和状态匹配的 200 ACK，以本地单调时钟计算截止。

Worker 配置沿用既有首尾空白处理，领取和结果 outbox 都使用同一个生效 ID。生效 ID 不符合 V1 字符或长度规则的实例在兼容期仍以原 ID 领取，只声明已有的非 V1 能力。严格模式上线前，先排空该实例的领取和待发 outbox，再配置新的合规 ID，按 ADR 0053 验证能力协商。普通任务的路径 ID 使用单个 UTF-8 转义段，回传 JSON 保留原 ID。四类检查点以生产方生成或校验的 UUID 作为队列任务 ID，提交时另按 V1 身份规则校验。

AI 队列没有停止信号，`TaskStatus.CANCELED` 仅为协议兼容保留。完成回传失败时，最终结果写入本地 outbox 并在原租约内重试。非末阶段候选使用检查点回调和独立的 `checkpoint-outbox`。条目锁覆盖原子保存到交付结束，恢复复用原 Worker、平台和单调时钟域。V1 POST 最多发送三次，主动 GET 核对最多一次，发送次数和硬截止随文件保存。只有未协商的领取可以使用旧的 `waiting_review` PATCH，旧回包丢失时保留未知诊断。明确的 `400/422` 在原租约有效时用固定失败事件移交最终结果 outbox。检查点和最终结果各有恢复线程，诊断文件按七天留存。最终阶段继续使用 completed。

结果 outbox 保存待发事件后唤醒原恢复线程。`run_once` 排空任务后有界等待对应新记录完成一次回传尝试或退出待发状态。恢复仍会重查因条目锁跳过的记录，输运失败仍沿用原事件及租约保存和重试。任务路径模板支持 `{task_id}`，配置加载时拒绝其他占位符。运行中遇到不可用的检查点路由，只保留该条目的安全诊断，后续条目仍可独立恢复。

代码风险分析和仓库画像读取 GitLab 凭据时，先核对控制面源，再用未经查询和片段解析的原始提示与本次领取 ID 匹配固定凭据路径，对路径中的任务 ID 单独转义。固定路径中的其他任务身份和歧义提示在发请求前拒绝。同源自定义端点继续使用原 URL。带字面斜杠的旧 ID 受生产方单段路由限制。

## 验证入口

本项目使用 unittest 和 `dev` 依赖组，当前未配置 mypy；公共接口类型按通用规则通过审查和现有契约验证。安装、全量测试、Ruff 和格式检查命令统一见[验证命令矩阵](../commands.md#ai-worker)。

| 变更 | 必须检查的入口 |
| --- | --- |
| 领取、分派、运行及回传 | `tests/unit/test_task_source.py`、`test_worker_dispatcher.py`、`test_worker_runner.py`、`test_worker_outbox.py`、`test_result_sink.py` 及 `test_worker_main.py` |
| V1 领取、检查点和终态心跳 | `tests/unit/test_worker_protocol_v1.py`、`tests/integration/test_task_lease_cancellation.py`，加控制面 `test_worker_protocol_contract.py` |
| 控制面通信与凭据 | `tests/unit/test_http_client.py`，加控制面 `test_worker_contract.py` 和相应任务协议验证 |
| 需求分析 | `tests/unit/tasks/requirement_analysis/test_executor.py`、`test_material_stage.py`、`test_review_stage.py`，加控制面的需求分析专项 |
| 功能用例校验与编号 | `tests/unit/tasks/functional_case_generate/test_validation.py`、`test_case_ids.py`、`test_revision.py` |
| 技能或签名下载 | `tests/unit/platform/test_skills.py`、`test_signed_download.py`，真实存储变化追加显式验收 |
| 其他模型任务 | 对应 `tests/unit/tasks/` 专项，报告和图谱使用各自执行器回归 |

同一单元格中的短文件名相对首个路径所在目录。新增任务必须添加其行为专项；变更模型运行时同时检查 `test_agent_factory.py`、`test_nanobot_adapter.py`、`test_pi_rpc.py` 等实际受影响入口。模拟模型回归不代表真实模型、GitLab 或 S3 已完成验收。
