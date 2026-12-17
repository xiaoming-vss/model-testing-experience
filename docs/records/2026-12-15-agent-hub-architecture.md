# Agent 接入中心与 CLI 详细技术设计

- 日期：2026-12-15
- 状态：评审提案，未实施，未变更跨项目契约
- 负责人：平台工程维护者（建议归口）
- 来源：[产品需求](2026-12-15-agent-hub-prd.md)、[前期调研](2026-12-15-agent-cli-research.md)、[七项查询清单](2026-12-15-agent-cli-operations.json)
- 关联规范：[控制面开发规则](../control-plane/development-rules.md)、[数据库治理](../control-plane/adr/0068-database-governance.md)、[Studio 分层](../studio/STRUCTURE.md)

## 1. 选型和接入边界

建议用 Go 构建离线 CLI，作为 apps 下拟新增的独立 cli 项目。优势是目标机无需 Python，代价是增加工具链、跨系统凭据适配和发布矩阵。P0 在实际目标系统验证签名、凭据存取与离线升级后再定版。沿用控制面的 Python 业务服务、MySQL 和现有 Worker，不为 CLI 新增常驻服务。

[现有认证依赖](../../apps/control-plane/src/testing_agent/api/deps_auth.py)将浏览器身份解析为用户 ID，[会话服务](../../apps/control-plane/src/testing_agent/services/auth_session.py)负责 JWT、账号状态和 token_version。若在此处把 PAT 同样转换为用户 ID，后续处理可能丢失授权范围。建议在同一进程中新增窄接口，显式传递授权上下文。代价是维护独立的请求和响应投影，收益是现有用户入口继续只认原凭据。原调研中的七个路径仅作业务映射参照。

| 拟议边界 | 身份 | 允许内容 |
| --- | --- | --- |
| /v1/agent-hub | Studio 用户 JWT | 本人审批、PAT 签发、授权管理、审计、项目扩展管理 |
| /v1/agent-auth | 公开限流发起，设备秘密换取结果 | 仅创建授权请求与轮询，不能读取业务数据 |
| /v1/agent | Agent Bearer | 已登记动作及受限响应，浏览器 JWT 和 Worker 令牌无效 |
| 原业务与内部路由 | 保持现状 | 不接受 Agent 凭据，禁止通用转发和凭据回退 |

[Studio Nginx](../../apps/studio/docker/nginx.conf.template) 和 [开发代理](../../apps/studio/vite.config.ts) 已转发 /v1。新增业务入口复用此路径。安装制品单独放置，避免被 SPA 回退规则返回 HTML。

## 2. 本地工程和命令生成

拟议包布局如下。仅入口负责进程退出，领域包不访问控制面数据库或导入后端项目。

| Go 包 | 职责与可替换边界 |
| --- | --- |
| cmd/mte、internal/command | 解析参数、选择 profile、渲染结果。业务快捷命令按顺序调用基础操作 |
| cmd/cataloggen、internal/catalog | 离线生成类型、命令、schema、帮助和兼容清单。生成结果可重复比较 |
| internal/auth、internal/profile | 设备授权、PAT 标准输入、系统凭据库、站点和身份选择。配置只保存凭据引用 |
| internal/transport、internal/output | 严格站点绑定、超时、请求 ID、响应大小上限、脱敏及退出码 |
| internal/skills、internal/release | 嵌入基础技能、校验分发清单、暂存与回滚。更新器不接收业务令牌 |
| internal/workflow | 有界分页、任务等待、回执恢复。通过假时钟和模拟服务测试 |

**生成流程**。P0 用[提案清单](2026-12-15-agent-cli-operations.json)中的 path 加上 /v1 核对现有业务来源。P1 以 agentPrefix 加 path 形成实际目标，构建时只绑定新 Agent 路由。未实现的目标必须使发布失败，禁止回退到用户接口。运行时不从远程下载命令定义。

1. 在锁定依赖的控制面环境调用 [app.openapi()](../../apps/control-plane/src/testing_agent/app.py)，取路径参数已转换为 camelCase 的最终结果。按方法和完整路径匹配，拒绝重复名称、未登记操作、任意 URL 和自定义认证头。
2. 将 args 映射到 path/query，保留字符串 ID、枚举与边界。序列化前校验必填字段。未指定 invalidated 与显式 false 分开。响应按服务端专用 DTO 正向选取字段，列表先按项目过滤再计算 total。禁止透传嵌套对象、下载地址、原始错误正文和用户管理字段。
3. 生成器按名称排序，输出契约版本和摘要。CI 对比前一版，删除、改类型、增加必填项、改变语义或扩大可见字段需评审。新增可选字段不自动公开。schema 只说明客户端支持的操作，实际权限由服务端决定。
4. 例如 `mte case list --project P --requirement R --invalidated false --page-size 20` 对应拟议 GET /v1/agent/projects/P/function-test-cases?requirementId=R&invalidated=false&pageSize=20。校验 R 属于 P。需求每页最多 100，用例最多 200。项目和迭代来源未定义该分页参数，不伪造服务端分页。

**输出契约**。stdout 单个 JSON，沿用 code、message、data，增设 meta.requestId、meta.truncated、meta.retryable。列表保留 items 和 total。stderr 只输出脱敏进度。退出码 0 成功、2 参数、3 身份、4 授权、5 业务冲突、6 暂时失败、7 结果未知、8 契约不兼容。保留控制面原业务码，1003 优先映射为需本人处理。分页中断保留已读 ID 和下一页，标注不完整。结构化正文缺失或被截断时提示证据不足，禁止据此断言没有覆盖。

## 3. 授权协议

采用 [RFC 8628 设备授权流程](https://www.rfc-editor.org/rfc/rfc8628.html)的交互方式，令牌传递参考 [RFC 6750](https://www.rfc-editor.org/rfc/rfc6750.html)。下列 JSON 端点为平台私有协议，不声明通用 OAuth 兼容性。生产使用 HTTPS，验证企业 CA，拒绝携带凭据跨源重定向。公开客户端标识只用于展示。

| 方法与拟议路径 | 输入 → 输出 | 服务端约束 |
| --- | --- | --- |
| POST /v1/agent-auth/device | clientName、请求操作 → deviceCode、userCode、verificationUri、expiresIn、interval | 设备秘密与人读短码分离。验证地址来自受信配置，短码只定位请求 |
| POST /v1/agent-hub/device/inspect | userCode → 设备、请求范围、过期时间、requestId | 用户登录后输入短码，限流，展示实际站点和设备核对提示 |
| POST /v1/agent-hub/device/decision | requestId、批准或拒绝、项目操作对、期限 → 状态 | 校验本人可授范围与请求范围，禁止空集变成全部。拒绝与批准互斥 |
| POST /v1/agent-auth/exchange | deviceCode → 等待状态或一次性 accessToken、grantId、expiresAt | 每次锁定请求，批准后重新核对账号和范围，签发与消费同事务 |
| POST /v1/agent-hub/pats | 名称、项目操作对、期限 → grantId、一次性 PAT | 只允许本人创建，响应禁止缓存，丢失后撤销再建 |
| GET /v1/agent-hub/grants、GET /v1/agent-hub/audit | 分页与过滤 → 本人授权或审计摘要 | 返回已授和当前有效范围，不回显秘密，按项目裁剪历史详情 |
| POST /v1/agent-hub/grants/{grantId}/revoke | 本人确认 → revokedAt | 同一撤销重复请求返回原结果 |
| POST /v1/agent/session/revoke | 当前凭据 → 已撤销 | 仅能撤销自身。离线清除本地引用时明确提示服务端状态未知 |

设备状态为 pending → approved → consumed，另有 denied、expired 终态。使用数据库时间核验有效期。建议试点有效期 10 分钟、初始轮询间隔 5 秒。pending 按间隔继续，slow_down 增加 5 秒，拒绝和过期立即停止。无等待模式返回验证地址、短码和本机不透明句柄，设备秘密保存在本机临时安全存储。并发兑换最多一次成功，响应丢失后通过接入中心撤销孤立授权再登录。

PAT 和浏览器签发的 Agent 令牌都使用可定位的公开标识与独立高熵随机秘密。服务端仅持有摘要，短码使用独立密钥计算摘要并限制尝试。禁止在 URL、进程参数、仓库、Skill、追踪和审计中记录秘密。脚本通过受保护的标准输入注入 PAT，未显式持久化时仅进程内使用。站点、账号、授权 ID 一起选择凭据。多身份不明确时停止，不自动使用更高权限账号。P1 不提供自动续期。

## 4. 控制面执行与数据设计

Router 登记操作，依赖构造 AgentPrincipal（userId、grantId、kind、operation），handler 解析专用 DTO，service 调用项目归属解析器与既有领域服务，repository 负责查询和锁。禁止在 handler 中直接访问 ORM。授权模板在签发时展开为项目与操作的有序对，避免项目 A 的写权限误用于只读项目 B。whoami 只读自身，项目列表只返回具有对应权限的项目。

**每次执行**。核验摘要、状态、到期与用户 token_version，再从资源反查项目。用例通过测试集和需求确认归属，迭代和需求按其项目校验。检查已授操作、当前成员权限和领域前置条件。资源不在可见范围时统一按不可见处理。列表查询必须在数据库过滤后分页。写事务内重新核对关键状态，锁顺序在各领域接入前与原服务统一。禁止在网络调用期间持有数据库锁。

### 逻辑表草案

沿用 [用户模型](../../apps/control-plane/src/testing_agent/models/user.py) 的内部主键与公开业务 ID 分离方式，普通公开 ID 用 core/sid.py。以下为拟议字段和约束，时间统一 UTC，摘要为固定长度二进制。状态枚举、非空、注释和索引需在 ORM 与基线同步。

| 表 | 核心字段 | 唯一性、索引与生命周期 |
| --- | --- | --- |
| agent_device_requests | request_id、device_digest、code_digest、requested_scopes、approved_pairs、approver_id、approved_version、grant_expiry、state、expires_at、next_poll_at、grant_id | 请求 ID 和设备摘要唯一。活跃短码摘要唯一，终态释放。按状态和到期清理，禁止兑换时重新放宽范围 |
| agent_grants | grant_id、user_id、kind、name、secret_digest、token_version、issued_at、expires_at、revoked_at、last_used_at | grant_id 唯一，按 user_id 与签发时间分页。撤销保留标识，账号禁用或版本不符立即拒绝 |
| agent_grant_actions | grant_id、project_id、operation | 三列联合唯一，项目与授权索引。项目删除清除授权明细，零明细无业务权限。自身操作独立判定 |
| agent_audit_events | event_id、request_id、user_id、grant_id、project_id、operation、target_id、outcome、reason_code、task_id、created_at | 按授权或项目与时间检索。签发前事件允许无 grant_id。保留历史标识，不级联删除，不存输入正文 |
| agent_write_receipts（P2） | grant_id、operation、request_key、project_id、payload_digest、state、domain_receipt_id、created_at | 授权、操作、请求键联合唯一，摘要涵盖目标与载荷。复用已有领域回执，未知结果不清理 |
| agent_skill_versions（P2） | project_id、skill_id、version、artifact_ref、digest、compatibility、publisher_id、published_at、withdrawn_at | 项目、技能、版本联合唯一。内容不可变，撤回停止新下载。对象删除复用文件生命周期 |

授权批准、签发、撤销与成功写入的审计跟随本地事务提交。拒绝与回滚事件在原事务结束后单独落审计，失败告警。对已有内部提交的服务，先调整事务归属或复用其领域回执，再开放写入口。撤销与写入以授权行锁串行，先提交的业务动作仍有回执。重试先重新鉴权，同键同载荷回查，同键异载荷冲突。已过期凭据不因存在回执恢复访问。

按[单基线 ADR](../control-plane/adr/0014-pre-release-single-baseline.md)，首发前只更新 Base.metadata 和唯一基线 20261103_0001_v1_baseline.py。已有开发库先备份与核对差异，不能假定再次 upgrade head 会自动补表。回滚优先关闭入口，保留授权撤销和审计数据。数据库恢复后先停用旧授权并重新签发，防止恢复已撤销凭据。

## 5. Studio、技能和私有分发

[受保护路由](../../apps/studio/src/app/router/routes.tsx)下拟设 /agent-hub 和 /agent-hub/authorize。接入中心按本人维度进入，安装、我的授权、项目技能、审计四个页签按权限展示。审批页独立显示站点、短码、客户端自报名称、逐项目操作和到期日。客户端名称仅作提示。PAT 只在创建成功的临时视图展示，关闭即清除，不进路由、全局缓存和错误上报。按 [Studio 界面规范](../studio/UI-GUIDELINES.md)和既有 feature 边界实现。

**版本发布**。构建独立二进制、内置 Skills、契约摘要和版本清单。清单包含版本、平台、架构、字节数、SHA-256、兼容协议区间及签名密钥 ID。发布端离线签名，验证根由企业可信渠道预置。先上传按版本不可变的制品，最后切换已签名清单。拟用同源静态路径 /agent-dist/，下载不携带业务凭据。安装器和离线包均需先验证可信签名和摘要，再同卷暂存、运行版本检查、原子切换。失败保留旧版本，拒绝未明确选择的降级。不得从同一未验证包自取信任根。

**技能生命周期**。内置技能跟随对应 CLI 版本。项目扩展通过拟议 GET /v1/agent/projects/{projectId}/skills 和按版本下载端点取得，每次校验项目与技能读取权限。发布者在 Studio 独立提交外部技能包，复用已有文件存储，保持与[默认技能](../control-plane/skills.md)隔离。清单声明目标 Agent、兼容版本、文件路径与摘要。默认只允许说明文档和静态参考资料，禁止绝对路径、越界路径、符号链接及安装脚本。文件数量与解包总量受限。安装前展示差异，在明确选择的工作区暂存，按站点和项目隔离。目标 Agent 无法隔离时禁止静默写入全局目录。锁文件记录上次摘要，本地修改时停止覆盖。撤销只阻止后续访问，不能远程收回已复制材料。

**配置**。建议由[部署模板](../../config/platform.example.toml)新增功能开关、可信站点、授权时限、制品路径与验证密钥引用，通过 [manage.py](../../scripts/manage.py) 生成运行配置。签名私钥仅放构建侧。默认关闭入口，不提交生成物或凭据。离线指无需公网安装，访问平台仍需内网连通。外部模型能否接收平台内容由企业数据政策决定。

## 6. 写入、任务与发布顺序

- **P2 候选与正式资产**。外部提交记录来源、需求、父版本和正文摘要。平台生成沿用任务 ID 与候选历史。混合模式保留父链。正式独立新增走既有创建服务，候选采用不自动落库。依照[完整用例变更](../control-plane/adr/0069-functional-change-list.md)和[覆盖核对](../control-plane/adr/0070-functional-coverage-reconciliation.md)，导入保留预览签名、原子回滚和既有重放语义。直接新增权不包含修改、失效或导入。无法从纯文本可靠识别来源，授予直接新增权时需明确提示。
- **P3 执行**。提交时验证环境、项目和动作，回执只记录已受理。等待超时返回任务 ID。查询、取消和报告分别校验，区分任务完成与测试通过。既有 [Worker 调度](../control-plane/adr/0067-runtime-control.md)保留。执行结果经专用 DTO 清理后返回。
- **P4 外部副作用**。发起人服务个人授权与 Agent 授权分别校验。将授权引用关联到领域任务，写许可签发前复核。沿用[集成账本](../control-plane/adr/0006-independent-integration-execution.md)，结果未知时停止自动重发。性能运行必须另授执行权并通过环境与监控校验。
- **发布**。P0 评审后先记录跨项目 ADR，向控制面、Studio、CLI 与部署维护者同步契约。P1 先发布关闭状态的控制面、核验数据库，再部署 Studio 和已签名 CLI，试点仅开放七项查询。逐域开启写能力。紧急关闭时拒绝新签发和业务访问，保留本人撤销和审计入口，已受理任务按领域规则处理。

## 7. 可复核性和交付门槛

| 阶段 | 必须验证的结果 |
| --- | --- |
| P0 来源检查 | 读取本地 app.openapi()，对清单每项核对 /v1 来源方法、必填参数、可选参数名、成功响应 data 或 items 字段及声明的分页上限。此次七项通过。未验证提案路由或运行时数据 |
| P0 发布检查 | 改动一个字段或注入未登记路由，生成检查应拒绝。目标系统断公网安装、篡改拒绝和升级回退均需实测 |
| P1 身份隔离 | 设备批准与拒绝竞争、并发兑换、PAT 重放、版本失效、跨凭据调用、资源 ID 越界、A 可写 B 只读的权限求交。检查审计和日志无秘密 |
| P1 业务验收 | 浏览器与 PAT 各执行一轮 PRD 中 21 条有效加 1 条失效用例的场景。核对第二页失败、字段裁剪、权限撤销和正文含指令时的输出 |
| P2 至 P4 | 并发撤销与写入、重复键冲突、候选版本变化、技能覆盖冲突、超时恢复、外部结果未知和回滚后凭据失效 |

首批系统架构、签名信任根、凭据有效期、审计保留期限和外部数据使用范围仍待评审。本文与 JSON 只作为评审记录。实施时由控制面维护唯一可发布的操作清单，历史记录不参与运行时加载。
