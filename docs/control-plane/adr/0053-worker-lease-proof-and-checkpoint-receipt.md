# ADR 0053：Worker 领取证明与 AI 检查点回执

- 状态：已接受
- 日期：2026-12-10
- 取代：—
- 被取代：—
- 关联：[ADR 0032](0032-replays-are-idempotent-for-the-original-identity.md)、[Worker 公共生命周期约定](../../agents/worker-conventions.md)
- 适用范围：Control Plane、AI Worker、API/UI Worker

## 领取能力与读取授权

在 claim 请求的 `capabilities` 中，AI Worker 和 API/UI Worker 发送 `lease-proof-v1`。Control Plane 启用发布开关后，为此次领取返回 `leaseProof`，覆盖 AI、API、UI 和 API/UI 统一领取。AI Worker 可分别发送 `checkpoint-receipt-v1` 和 `heartbeat-ack-v1`，在领取响应中读取 `checkpointDeliveryVersion: 1` 和 `heartbeatAckVersion: 1`。三项能力按领取独立协商。

V1 身份字段使用可打印 ASCII（`0x20` 至 `0x7E`），排除逗号与首尾空白，允许内部空格。Worker ID 最多 120 个字符，任务、尝试和运行 ID 最多 64 个字符。保护读取的头与查询别名、AI 检查点 POST 的身份字段和 GET 的身份头使用同一规则。消费方须逐字透传原身份值。控制面拒绝不符合格式的值，不执行转码或规范化。

领取实际协商任一 V1 能力时，在选取队列前校验 Worker ID。严格读取开启时适用于所有 AI/API/UI 领取，严格检查点开启时适用于所有 AI 领取。身份无法使用时，领取返回 400，队列仍可由合法 Worker 领取。未协商且对应严格模式关闭时，旧领取保留既有身份规则与无身份头读取流程。

AI/API/UI 快照及 AI 的 `llm-credentials`、`gitlab-credentials`、`ui-surface-browser`、`requirement-document` 使用 `X-Worker-Token`、`X-Worker-Id`、`X-Attempt-Id`（AI）或 `X-Run-Id`（API/UI），随同领取得到的 `X-Worker-Lease-Proof`。API 集合和 UI 套件使用父运行的 `runId`。接受 `workerId` 与 `attemptId` 或 `runId` 查询别名，两个来源必须相同。证明仅支持头部。证明显式提供时始终验证，Worker 在本次领取的内存内持有证明，仅向 Control Plane 源发送鉴权头。

合格读取要求已领取或运行中，租约非空且严格晚于当前 UTC，队列行与原身份、发起人权限及冻结源均有效。带证明的请求仍需检查数据库实时状态。证明签名使用 HMAC-SHA-256，绑定版本、密钥 ID、任务域、队列行主键、任务 ID、尝试或运行 ID 和 Worker ID。此协议依赖队列行领取后不再用于其他领取。受保护读取返回 `Cache-Control: no-store`。需求图片、修订附件、API/UI 文件、性能读取及既有事件各自沿用原请求协议。

| HTTP | 消费方语义 |
| --- | --- |
| 400（网关可返回 422） | 身份不全、格式错误、重复或歧义，或者严格模式缺少证明 |
| 401 | 共享 Worker Token 无效 |
| 403 | 持有者、证明或发起人授权校验失败 |
| 404 | 当前域内任务或资源不存在 |
| 409，业务码 409 `ErrWorkerLeaseLost` | 运行身份失配，或任务未领取、已停止、已终结、租约缺失或过期 |
| 410，业务码 410 `ErrWorkerAttemptGone` | 已核对原持有者，队列仍活跃且阶段已明确替换或退役原尝试 |

缺省读取身份的兼容请求在尝试已退役时返回 403。身份或授权拒绝按对应协议终止本地运行。传输错误、429 和可恢复的 5xx 仅在本次领取的剩余窗口内有界重试。浏览器、GitLab 凭据和文档等延迟读取使用与快照相同的领取身份。文件票据由对象存储客户端消费。

## AI 检查点与心跳

通过 `POST /internal/ai-worker/tasks/{taskId}/checkpoints/{stage}` 提交 `{workerId, taskId, attemptId, configJson, resultSummaryJson?}`。每个顶层字段接受 camelCase 或对应的 snake_case，可混用；同一字段不能同时使用两种名称，即使值相同。两个 JSON 字段是对象，省略或显式空的摘要统一为 `null`。拒绝重复 JSON 键、非有限数和摘要中的 `_checkpointReceiptV1`。摘要是 Python `json.dumps` 对归一到 `{"configJson": ..., "resultSummaryJson": ...}` 的载荷使用 `sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False` 的 UTF-8 编码，再取 SHA-256 小写十六进制。保留嵌套键、Unicode 字符及整数、浮点数的区别。生产方和 AI Worker 共用[摘要黄金样例](../records/worker-checkpoint-digest-v1.json)。

成功与精确重放均返回 200 `{taskId, attemptId, stage, payloadDigest, accepted: true, replayed}`。幂等键为原任务、原尝试和阶段，同时验证原 Worker。同键不同摘要返回 `409 ErrCheckpointConflict`（业务码 4191）。旧提交已经成功但无回执时新提交返回 `409 ErrWorkerLeaseLost`。在同一 URL 上用 GET 和 `X-Worker-Id`、`X-Attempt-Id`、`X-Checkpoint-Digest` 查询，精确命中返回重放回执，缺少可验证提交返回 404，Worker 不匹配返回 403，摘要冲突返回 409，已知清理的历史尝试可返回 410。历史回执可在租约结束后核对。

发布沿用候选写入事务。同一提交保存队列成功和尝试的内部 `_checkpointReceiptV1`，数据库结构保持原样。回执仅由控制面写入，独立于候选的采用、替换和删除，并随对应尝试清理。兼容 `PATCH /progress` 的 `waiting_review` 和 204 响应，已配置签发密钥时，能够规范化的旧提交也保存回执。旧请求中的重复键继续按旧解析规则处理，含重复键的对象或 JSON 字符串字段均不生成回执。新旧发布入口均在取得阶段及尝试锁后、构建候选后复核原租约截止，过期时回滚整个提交。AI Worker 在领取协商成功后使用 POST，坏 ACK 或 404 后只能按新协议核对。未协商时可使用旧 PATCH。没有签发密钥时，新的有效 POST 返回 503 且不写候选，原有可验证回执仍支持 GET 与精确重放。

回执内部只保存 `kid`、摘要和签名。控制面按 `kid` 从服务端密钥环取得原始密钥，再派生与领取证明独立的检查点专用 HMAC-SHA-256 密钥。签名绑定 `kid`、任务、尝试、阶段、Worker 和摘要。验签仅承认已发布尝试的完整签名。历史业务摘要可以包含同名键，任意旧格式或从集成接口密钥派生的签名均不予验证，已签回执复制到其他尝试也无法验证。无法验证的历史成功只表示曾完成业务交付，精确 GET 返回 404、POST 返回 `409 ErrWorkerLeaseLost`，不会补签、重写候选或据此认定同一载荷。查询结果不暴露密钥 ID 或签名。

AI 心跳请求在协商后发送 `X-AI-Heartbeat-Ack: 1`，取得 200 `{taskId, workerId, renewed, terminal, leaseExpiresAt}`。活跃提交返回 `true,false,UTC RFC3339 截止`。终态返回 `false,true,null`，先校验已提供的任务及尝试 ID，只回显请求 Worker ID。V1 活跃及终态请求的显式空字符串或 `null` 关联 ID 返回 400，仍接受省略。原请求保留 204。见 [ADR 0032](0032-replays-are-idempotent-for-the-original-identity.md)。

## 部署、密钥轮换与回滚

1. 在所有 Control Plane 副本配置同一服务端密钥环。运行配置段为 `[worker_protocol]`，平台源配置段为 `[control_plane.worker_protocol]`。默认 `advertise_v1 = false`、`strict_reads = false`、`strict_checkpoints = false`、`signing_kid = ""`、`verification_keys = {}`。为密钥环独立生成随机的 32 字节密钥并编码为十六进制，仅分发给 Control Plane。任何存在或曾分发给 Worker 的凭据都不得用作密钥环原料。启动时对密钥环所有条目校验，包括保留的旧验证密钥。它们不能与共享、集成或性能 Worker 令牌、集成接口密钥或 JWT 密钥相同，也不能用这些凭据的十六进制编码。存量配置若共用 `security.integration.key` 与 Worker Token，可保持既有集成认证，另外生成独立密钥环并部署到全部副本后再签发。曾被 Worker 获知的环密钥应移除并换新，不能保留作验签。
2. 所有 Control Plane 副本先部署支持本 ADR 的版本，再把 `advertise_v1` 启用到全部副本。AI Worker 与 API/UI Worker 实例在参与 V1 协商前，确认实际使用的 Worker ID 符合上述格式。已有不符合格式的 ID 可继续用于旧领取，计划参与 V1 的实例先排空原领取，再配置符合格式的 ID。旧客户端和未带证明的在途领取可继续兼容读取，并会计入遗留流量。
3. 汇总所有实例的结构化日志计数增量 `worker_legacy_read_total` 和 `ai_worker_legacy_checkpoint_total`。仅当两项连续至少 24 小时无增量、全部实例已升级且未协商的旧领取全部排空，才启用 `strict_reads` 和 `strict_checkpoints`。`strict_checkpoints` 启用后，旧 PATCH 的 `waiting_review` 返回 `409 ErrWorkerLeaseLost`，普通 PATCH 进度与旧心跳继续可用。观测缺口不计入零流量窗口。切换演练须覆盖在途任务、旧领取和 API/UI 停止。
4. 轮换时先在全部副本加入新验证密钥，再滚动切换到新的 `signing_kid`。旧验证密钥至少保留到它签发的活跃领取全部排空，且它签发的回执随历史尝试清理或已退出承诺的精确核对范围。无法逐领取确认时，保留到轮换前所有活跃的 AI/API/UI 领取排空。持续心跳可以延长租约，固定等待一个租约时长无法代替排空。只要历史回执仍需查询，就继续保留旧密钥。提前移除会令相应历史回执无法验证。
5. 回滚先全量关闭 `strict_reads` 和 `strict_checkpoints`，再按需关闭 `advertise_v1`。保留签发 ID 和完整验证环以接收已协商的提交。确认这类领取排空后，可以清空签发 ID、保留验证环，以继续查询历史回执。待交付检查点完成或记录为待核对后再降级 Control Plane。回滚期间持续监测现有检查点和兼容流量。

Compose 与本地运行通过 `manage.py configure` 传入 TOML 密钥环。Helm 的 `config.worker_protocol.verification_secret` 引用现有 Kubernetes Secret，键 `verification-keys.json` 保存同一 `{kid: hexKey}` JSON 对象，由环境变量 `MTX_WORKER_LEASE_VERIFICATION_KEYS` 加载。Deployment、迁移 Job 和默认技能同步 Job 都加载控制面运行配置，并引用同一个 Secret。任何非空 `signing_kid` 都须符合 `[A-Za-z0-9_-]{1,32}` 并配置 Secret 引用，包括广告关闭的回滚阶段。K8s 预检验证引用和格式，启动时验证实际密钥环内容、隔离约束和签发 ID 是否存在。添加密钥后滚动重启所有副本，确认新配置全部生效后再切换签发 ID。密钥环不得进入 Helm values、ConfigMap 或 Worker 配置。

两个遗留计数由 `testing_agent.worker_protocol` 以 INFO 级 JSON 日志上报，采集 `metric` 与 `increment` 后按实例汇总。`worker_legacy_read_total` 额外提供 `domain` 和 `reason`（`identity_missing` 或 `proof_missing`）。计数包含符合旧请求形态的请求，包括切换后被严格开关拒绝的调用和后续授权或状态检查拒绝的调用。旧检查点仅统计 `waiting_review` PATCH。反向代理须透传新头及 GET/POST 路由，并关闭涉及这些端点的原始查询与请求头日志。

## 响应字段兼容核对

- 生产方由 Worker 路由与 Pydantic 响应模型提供可选领取字段、V1 ACK 和现有错误信封。V1 检查点缺少可信回执时，GET 返回 404，已终态 POST 返回 409。签名仅保存于尝试输出上下文，候选和面向用户的运行详情不投影该字段。
- Studio 走 `/v1` 的业务接口。源码核对未发现对这三个内部 Worker 路由、协商字段或内部回执键的依赖。可见状态和候选详情保持既有字段定义。
- 现有 AI Worker 领取响应忽略未知字段，继续使用 204 心跳和 PATCH 进度。现有 API/UI Worker 保持统一及分域领取、各自快照结构和停止协议。能力未启用时领取响应省略新字段。集成与性能 Worker 继续通过各自独立路由运行。跨版本消费与新版能力的落地和端到端验证在阶段 2 完成。
- 历史导入沿用现有用例、接口、需求和禅道输入格式及字段规则。旧业务摘要里无法验证的同名键按无可信回执处理，历史运行的候选和导入状态继续可读。
- 已保存快照沿用现有冻结输入和缺省规则。领取、ACK 和回执字段不写入快照。真实 MySQL 与快照、历史导入回归按[验证命令矩阵](../../commands.md#control-plane)执行，生产端的 24 小时观测和两类 Worker 的真实联调单独验收。
