# 控制面（control-plane）

[UI 录制生成](ui-recorded-generation.md)

平台的浏览器后端与业务状态管理服务。组织测试资产、AI 生成任务、人工审核与导入、执行调度、权限、外部集成凭据与报告，并向浏览器提供 `/v1/*`、向 Worker 提供 `/internal/*`。

这是 Go 控制面的 Python 重写版本，保留原 `/v1` 与 `/internal/*` 契约。领域术语见 [CONTEXT](CONTEXT.md)。

[通用后端规则](../agents/backend-development.md)适用于五个后端项目；[控制面开发规则](development-rules.md)补充本项目的 Web、权限、数据库和事务验证入口。新增开发和相关修改同时按两份规则执行。Service 直接 SQL 的允许清单和纯读迁移状态见 [Service SQL 边界](service-sql-boundaries.md)；请求模型的未知字段与更新三态约定见 [请求契约](request-contracts.md)。

集成远端写入由独立 integration-worker 执行，控制面保留授权、写入意图、账本与结果事务。
未启用的范围不能回退到旧同步写入口；未知写入不能自动重发。约束以
[ADR 0006](adr/0006-independent-integration-execution.md) 为准，交付与外部验收记录见
[实施记录](integration-worker-implementation.md)。

[需求维度测试设计接口](requirement-design.md)

[生成链、候选与当前内容及正式资产导入来源](generation-chain.md)

[统一 AI 执行模型与切换前历史清理 ADR](adr/0010-unified-ai-execution.md)

[单阶段 Browser-Use UI 录制决策](adr/0096-single-stage-browser-use-ui-recording.md)

[项目级接口库 ADR](adr/0012-project-interface-library.md) · [项目测试数据版本 ADR](adr/0050-project-test-data-versions.md) · [隔离验收记录](../records/2026-12-07-project-test-data-verification.md)
｜[API 历史匹配与确认契约](api-interface-match-contract.md)
｜[接口配置切换实施记录](records/2026-12-10-api-dual-track-retirement.md)

[元素库接口](ui-element-library.md)

[本地开发库性能运行字段升级记录](records/2026-11-20-perf-run-local-db-upgrade.md)

## 运行时与依赖

- Python 3.12（`.python-version`），包管理使用 uv（`uv.lock`）
- FastAPI + uvicorn、SQLAlchemy 2 async + Alembic、MySQL（`asyncmy`）、Pydantic v2
- 认证与授权：PyJWT、bcrypt、PyCasbin；报告输出使用 reportlab
- 开发依赖在 `[project.optional-dependencies] dev`，需要 `--extra dev` 才会装入

## 源码结构

`apps/control-plane/src/testing_agent/`：

| 路径 | 作用 |
| --- | --- |
| `main.py` | 启动入口，调用 uvicorn 加载 `app.py` 的工厂函数 |
| `app.py` | 应用装配、异常处理、OpenAPI 契约改写 |
| `modules/<业务域>/routers/` | 路由注册，由 `app.py` 挂载 |
| `modules/<业务域>/handlers/` | 薄 HTTP 处理层，被 router 调用 |
| `services/` | 业务服务；AI 执行、Worker 分域处理、Bug 导入分别组织为子包 |
| `repositories/` | 数据访问 |
| `models/`、`schemas/` | ORM 模型与请求/响应模型 |
| `core/` | `config.py`、`security.py`、`enums.py`、`errors.py`、`sid.py` |
| `db/`、`domain/` | 会话与基础层、领域值对象 |

调用层次为 router → handler → service → repository → model。注意 `api/` 目录下只有依赖注入与鉴权校验（`deps.py` 门面及按域拆分的 `deps_*.py`），业务路由不在此处。

AI 生成任务按能力装配，HTTP handler 直接获取所需的查询、管理或工作流对象。
旧的 `services/ai_generate_task.py` 与 `get_ai_generate_task_service` 已移除，不再维护总入口的
转发方法或常量/序列化函数重导出。下表中的模块默认位于 `services/`，装配入口位于 `api/deps.py`（兼容门面）和 `api/deps_*.py`（按域实现）。

| 模块与公共能力 | 职责 |
| --- | --- |
| `ai_task_scope.py` / GenerationAccess | 当前成员动作、任务/运行归属、父资源先于子资源的锁顺序；不提交事务 |
| `ai_task_queries.py` / GenerationQueries | 任务列表/详情、运行详情与分页历史；代码风险详情保留 report，历史摘要不读取正文 |
| `ai_task_commands.py` / GenerationTaskCommands | 任务创建、修改、删除与运行删除；业务命令保留各自提交点 |
| `repository_profile.py` / RepositoryProfileService | 冻结当前采用的需求材料与全部仓库工作分支 HEAD，组装画像快照；不解析基线、不生成 diff |
| `ai_run_launcher.py` / GenerationRunLauncher | 准备快照、重查权限、发起运行；阶段派发使用 `stage_storage/dispatch.py` 的显式写入 |
| `generation_candidate_commands.py` / GenerationCandidateCommands | 候选编辑、派生、优化与处置；不创建正式资产 |
| `generation_chain.py` / GenerationChainService | 需求生成链全景与阶段视图；读取候选和当前采用内容，不导入正式资产 |
| `ai_report.py` / TestReportWorkflow | 报告任务、运行及 PDF 导出 |
| `api_generate_import.py` / ApiCandidateImporter | API 候选冲突预览、确认覆盖及正式资产事务 |
| `function_generate_import.py`、`ui_generate_import.py` | 功能/UI 候选正式导入；各入口负责原有提交与回滚语义 |
| `ai_task_access.py` / CandidateImportContext | 正式导入通过该协议复用 GenerationAccess 的仓储和需求权限校验，导入与回执共用事务 |
| `domain/ai_tasks.py`、`ai_task_output.py` | 纯任务规则与常量、产物解析及快照/响应序列化；调用方直接引用实际归属 |
| `stage_storage/dispatch.py` | 协调 stage、attempt、queue 的显式写入；flush，不提交调用者事务 |

工作流通过明确的构造参数获取依赖。`RequirementDesignService` 显式接收工作区查询仓储、
任务仓储、归档仓储、访问检查和任务管理能力；装配时共享同一请求会话，
保持关闭旧授权快照、项目→迭代→需求加锁、重查当前权限和业务入口提交的顺序。
审核与正式导入继续独立，阶段尝试冻结本人模型授权，同一派发请求重试保持幂等。

功能用例的本地操作与外部导出也有独立入口：

| 模块 | 职责与约束 |
| --- | --- |
| `function_test_case.py` / FunctionTestCaseService | 本地查询、创建、编辑、删除；不装配禅道客户端 |
| `function_case_import.py` / FunctionCaseImporter | 文件读取后的内容验证与本地导入；完整处理后一次提交，异常请求会话撤销未提交数据 |
| `function_case_export.py` / FunctionCaseExporter | 本人授权、目标核验、预览及结果汇总；结束只读事务后委托写入工作流 |
| `function_case_push_flow.py` / FunctionCasePushFlow | 冻结批次、当前权限与目标复查、意图提交、一次远端写入及回执事务；拥有提交责任 |
| `function_case_push_journal.py` / CasePushJournal | 稳定映射、一次许可和安全回执；不隐式提交或回滚调用者事务 |
| `zentao_case_gateway.py` | 请求内目录复用、明确编号的远端读写及内容核对；不按标题决定更新，不重试写入 |
| `function_case_access.py` / FunctionCaseAccess | 共用资源归属与项目动作检查；本地读写和导出仍使用各自要求的动作 |
| `domain/function_case_export.py` | 普通值对象到禅道载荷的纯转换；保留结构化多行步骤、旧文本、优先级与步骤/预期补齐 |
| `import_payload.py` | 功能/API/UI 等资产导入共用的文件读取与 YAML/JSON 信封解析，不依赖 API 集合业务模块 |

API 导入的专用校验与实体转换继续由 `api_import_payload.py` 和 `api_import_entities.py` 负责。
远端导出的部分成功保留逐项结果，本地事务失败不代表撤销了远端操作。

## 模块接口与事务责任

以下路径相对 `src/testing_agent/`。保留同一控制面部署和业务数据库，模块划分不增加远程调用。

| 职责与公共入口 | 隐藏的实现及调用约束 |
| --- | --- |
| `services/auth_session.py` 的 SessionService、本地/LDAP 登录模块 | 验证当前账号和会话；项目授权仍使用 `project_access` 与 `domain/project_policy.py`，资源归属不能由角色替代 |
| `services/stage_storage/dispatch.py` 的 `dispatch_stage_attempt` | 显式接收阶段派发参数；查询投影在 `repositories/auxiliary_execution.py`，普通 repository.commit 不推进执行状态 |
| `repositories/worker_task.py` 的 execution_context | 返回 `domain/worker_context.py` 的明确上下文；不向 WorkerTask ORM 临时附加业务字段 |
| `services/worker_lease_recovery.py` | 批量锁定过期领取，更新队列与业务记录后提交；事务成功后才通知订阅者、清理调试记录或推进性能测试集。集成写入沿独立恢复协议 |
| `services/worker_task.py` 的 ai_worker_task | 查找任务并检查当前执行授权；文档及技能入口复用它，调用方仍检查所需租约/资源条件 |
| `services/worker_domains/` | AI、API、UI 各自维护快照和结果规则；公共协调层管理领取、租约与事件身份，集成写入使用独立协议 |
| `services/personal_credentials.py` 的 PersonalCredentialAccess | 先检查本人归属、供应方、范围和状态，再解密；供应方查询与绑定不依赖连接管理的私有方法 |
| `services/integration_connection.py` 与 `services/integration_connections/` | 门面保留连接读写、权限及项目级列表查询；GitLab、MCP、LLM 的凭据校验与外部认证在 provider 模块中实现，共享事务、加密和字段更新留在 common。旧的 `/integrations/{provider}/connections` 管理路由已删除，页面只能通过项目基础服务接口管理连接 |
| `services/bug_import/` | 远端读取、准备、本地写入和文件处理分开；事务提交由导入编排负责，提交后的附件失败不回滚已创建 Bug |
| `file_verification.py` | 核验代次领取、事务外复制和当前权限/CAS 发布；持久保留未知对象回收依据 |
| `skill_storage.py` / SkillPublisher | 项目上传、默认同步、旧路径迁移共用批次发布；复制目标独占、清单原子切换 |
| `stored_file_cleanup.py` | 有界领取与清理租约，事务外删除，按代次及对象键记录结果；关联仍归原业务事务 |
| `services/resource_deletion.py` 的 ResourceDeletion | 删除前业务检查与生命周期协调；`repositories/deletion.py` 只负责锁定和关联清理；最终提交由调用者负责 |
| `services/integration_bug_state.py` 的 IntegrationBugState | 本地证据应用与状态投影；恢复记录通过显式能力传入，生命周期不反向依赖完整步骤执行器 |

新增业务命令必须明确提交者。可复用写入辅助方法不能隐式提交；远端成功不能由本地回滚撤销。
修改执行与删除时继续覆盖旧回传、未知写入、授权撤销及并发保护，不用统一重试掩盖各域差异。

`tests/test_architecture_layers.py` 检查层次依赖、源码静态导入无环、跨模块私有调用、
禁止 ORM 命令临时字段、查询模块写事务、重新引入 AI 总入口，以及测试准备不导入被收集的测试模块。
这些静态约束不能证明动态依赖和业务行为正确，仍需对应行为测试。

## HTTP 诊断

`core/http_diagnostics.py` 在入口校验单个规范 UUID 格式的 `X-Request-ID`，不合法或重复时
重新生成，并通过响应头、request.state 和 ContextVar 传递同一标识；请求结束后重置上下文。
日志使用 `testing_agent.http`，只记录方法、路由模板、HTTP 状态、已知业务错误码及耗时。
未知异常记录异常类型与模块/函数/行号，省略消息、源码、局部变量和请求内容。
异常链最多记录 8 项、每项最多 40 帧，避免错误输出无界增长。

未开始响应的未知异常返回既有 500 信封，不把原异常交给服务器重复打印。
已开始的流式响应无法替换为 500，记录安全异常后以脱敏的中止异常结束；
日志中的状态保留已发送状态，不能据此认为流式输出成功完成。
成功的 Worker 领取/心跳摘要使用 DEBUG，其余正常请求摘要使用 INFO，未知异常使用 ERROR。
官方 `mtx-control-plane` 启动入口关闭 Uvicorn 默认 access log，并配置该命名 logger；
自行直接启动 Uvicorn 时也应采用等价配置，以免另行记录原始路径和查询。

诊断契约由 `test_http_diagnostics.py` 验证，包括上下文并发隔离、隐私、错误信封、
流式失败以及启动日志配置。完整整改状态已于 2026-11-18 收口，方案与实施记录已归档删除。

## 数据库读取与历史列表

表与字段的业务说明使用 MySQL 原生 `COMMENT`，在 SQLAlchemy 模型中随结构定义维护，并随唯一基线写入数据库；库的用途、查询方法及后续维护约定见[数据库结构描述](database-schema.md)。

迭代列表 `GET /v1/projects/{project_id}/sprints` 只返回迭代数据。需求列表使用 `GET /v1/projects/{project_id}/requirements`，支持可选 `sprintId` 筛选及 `page` / `pageSize` 分页（默认 1 / 20，最大每页 100 条），按创建时间和数据库 ID 倒序返回 `items` 与筛选后的 `total`。每项包含 `sprintName`、文档元数据和软件仓库关联摘要，不查询或返回 `documentContent`。禅道绑定只保留项目级，通过 `/v1/projects/{project_id}/bindings` 读取和修改；迭代、需求列表不再返回 `zentaoBinding` 摘要。`test_project_list_queries.py` 验证分页、权限隔离和大字段排除。

`GET /v1/sprints/{sprint_id}/requirements` 同样支持 `page` / `pageSize`（默认 1 / 20，最大 100），返回不含 `documentContent` 的需求元数据摘要；单条需求详情继续返回正文。`test_sprint_requirement_pagination.py` 验证分页、边界、权限和大字段排除。

AI 任务与资源绑定的普通读取不使用 `FOR UPDATE`；修改时通过明确的 `get_*_for_update` 查询锁定父资源和运行，避免与删除或导入并发。代码风险运行在准备 GitLab 快照时不持有这些写锁，落库前重新检查父资源、任务归属和执行权限。Worker 领取及写回、覆盖导入和删除仍保留原有锁保护。

六类 AI 运行历史 HTTP 接口返回分页摘要：`page` 从 1 开始，`pageSize` 默认 20、最大 100，按创建时间和数据库 ID 倒序。响应包含 `items`、匹配条件的 `total`、`statusCounts` 和任务范围内的 `latestRun`。摘要保留阶段、审核、导入、错误和时间信息，使用 `availableArtifacts` / `hasResult` 表示产物是否存在，不返回 `snapshotJson`、`configJson`、`resultYaml` 或解析后的报告。完整内容仍从单次运行详情接口读取。功能用例运行支持 `pipelineFilter`，先在数据库筛选，再分页；`latestRun` 不受筛选或页码影响。

六类 AI 任务列表同样分页：`page` / `pageSize` 默认 1 / 20、最大 100，支持 `sprintId`、`requirementId`、`keyword` 筛选。列表返回任务元数据、`statusCounts` 和每个任务的 `latestRunStatus`，不再返回可能较大的 `sourceContent`；正文仍从任务详情接口读取。`status` 筛选仅用于 `code_risk_analysis`，取值为 `in_progress` / `success` / `waiting_review` / `failed`，其他任务类型传入时返回 400。`statusCounts` 不含当前状态筛选，因此各状态档计数在翻页时保持稳定。`test_ai_task_list_pagination.py` 覆盖分页、筛选、计数、权限和列表大字段排除。

UI 套件运行历史 `GET /v1/ui-test-suites/{suite_id}/runs` 与 API 集合运行历史 `GET /v1/api-collections/{collection_id}/runs` 支持 `page` / `pageSize`（默认 1 / 20，最大 100），返回 `items` 和筛选后的 `total`，按 `created_at`、数据库 ID 倒序。唯一基线已包含 `api_collection_runs` 的 `(collection_id, created_at, id)` 复合索引；`ui_test_suite_runs` 复用已有的 `(suite_id, created_at, id)` 索引。

`repositories/auxiliary_execution.py` 只查询本页及最新运行的轻量记录，不把大字段加载到 ORM；`repositories/latest.py` 通过窗口函数按创建时间、ID 筛选每个资源最近一次运行。代码风险快照批量读取功能/API/UI 用例、API 断言及最近执行摘要，每日统计只读取最新状态与计数，不传输执行日志、请求快照或全部历史。

代码风险建 run 时按需求关联软件仓库上的基线与工作分支，通过当前执行人的个人连接解析仓库克隆地址和两侧 commit；解析结果固化进快照，任一仓库失败整次 run 创建失败。需求没有关联软件仓库，或关联缺少分支/基线、基线与工作分支相同时直接拒绝，不在运行期回退历史推断。

唯一基线包含 AI 任务列表、AI 运行历史、共享绑定、Bug 列表以及 API/UI 最近运行的七个联合索引，保留既有唯一约束与外键索引。空库初始化和回退由 `test_initial_schema_migration.py` 验证；`test_database_read_paths.py` 覆盖权限、分页、大字段排除、相同创建时间的 ID 排序，以及 1 / 100 条用例下固定的批量查询数。

## 配置

启动时按 `--config/-c` 参数、`APP_CONF` 环境变量、`config/local.toml` 的顺序确定配置文件路径。本地独立启动由 `scripts/manage.py` 生成 `config/local.toml` 并注入 `APP_CONF`；容器内为 `/app/config/local.toml`。

顶层配置段：

```toml
env = "local"                     # local 时开启 uvicorn reload
[http]                            # host、port
[security.jwt]                    # key、user_expire_hours、super_admin_expire_hours
[security.integration]            # key，用于集成凭据加解密
[security.worker]                 # key，Worker 调用内部接口的令牌
[data.db.user]                    # 连接池、dsn
[storage.s3]                      # 对象存储连接与签名参数
```

## 命令

在 `apps/control-plane/` 下安装依赖、启动和迁移：

```sh
uv sync --locked --extra dev
uv run --locked mtx-control-plane
uv run --locked --extra dev alembic upgrade head
```

检查与测试命令（`scripts/check.py`、pytest、Ruff、mypy）统一见[命令矩阵](../commands.md#control-plane)。也可在仓库根目录用 `python3 scripts/manage.py run control-plane` 和 `python3 scripts/manage.py migrate`，由统一配置生成 `config/local.toml`。

## 对外接口

默认监听 9000（Dockerfile `EXPOSE 9000`，代码兜底值、示例配置和镜像一致）。

- `GET /v1/health`：健康检查
- `/v1/*` 业务接口：路由模块挂在 `/v1` 前缀下，覆盖登录注册、项目与成员、迭代、需求、功能/API/UI/性能测试资产与运行、各类 AI 任务、禅道与 GitLab 与 LLM 集成、监控接入、共享服务、资源绑定与项目技能
- `/internal/ai-worker/*`、`/internal/ui-worker/*`、`/internal/api-worker/*`、`/internal/integration-worker/*`、`/internal/perf-worker/*`：Worker 面路由模块，各自使用独立令牌
- `GET /swagger/index.html` 返回 `{"url": "/docs"}`，兼容原 Go 契约

## 鉴权

- 浏览器请求使用 `Authorization: Bearer <JWT>`，HS256，载荷键为 `userId` 和令牌版本 `ver`；账号状态、改密、禁用、登录锁定、超级管理员与删除规则详见 [认证、账号与系统管理员](authentication.md)。
- 认证、会话、项目策略和执行授权的职责、权限矩阵与回归入口见 [认证与权限模块](auth-permission-modules.md)。
- 2026-10-20 的全项目检查与后续整改批次已于 2026-11-18 完成收口并归档。
- Worker 请求使用 `X-Worker-Token` 头，值等于 `security.worker.key`

## 外部调用

- 禅道：通过项目保存的 MCP 端点访问，实际实例由 MCP 提供；只使用操作人本人的 Token
- GitLab：直连 `/api/v4/*`，使用操作人的个人访问令牌
- LLM：按任务向 AI Worker 下发 `/internal/ai-worker/tasks/{id}/llm-credentials`

## 正式用例失效

功能、API、UI 和性能用例统一用 `invalidated_at` 表示生命周期：空值有效，非空已失效。失效不是 `enabled` 执行开关，也不是软删除；用例仍占用名称/标题并保留在原测试集或 Collection，历史运行、测试单条目、执行结果和冻结 AI 快照不变。结构与决策见[数据库结构](database-schema.md#正式用例失效标记)和 [ADR 0026](adr/0026-case-invalidation-marker.md)。

- 四类列表接口接受可选 `invalidated`（`true` / `false` / 省略），响应返回 `invalidatedAt`；功能用例库分页查询同样在服务端筛选。
- 项目级批量端点 `POST /v1/projects/{project_id}/{function-test-cases|api-cases|ui-test-cases|perf-cases}/batch-invalidation` 接收 `{caseIds, invalidated}`，要求项目 `write` 权限，按项目范围整体成功或失败；重复失效保留首次时间。
- 新的 API/UI/性能单用例运行拒绝失效用例；Collection、UI 测试集和性能测试集运行在控制面过滤失效用例，全部失效时返回“没有有效用例”。控制面在创建任务前完成过滤，四个 Worker 的执行协议不变。
- 测试单新加入失效用例整体拒绝并返回 `invalidCaseIds`；既有执行条目仍可分配、执行和记录结果。
- 代码风险分析与 UI 生成的用例输入只读取有效用例；生成候选导入覆盖同名用例时清空失效标记。API 每日统计的用例分母只统计有效用例，功能/UI 历史统计不重算。

## 迭代每日统计

功能/API/UI 执行指标和缺陷指标均从平台本地记录统计，不依赖禅道个人授权。手动更新仍受项目写入权限控制；历史快照中缺陷未采集的空值保留原有显示语义。

三类执行指标共用同一口径：只有真正执行并给出结论的用例计入「已执行」，通过计入「通过」，失败/阻塞/异常/超时/取消计入「失败」（即未通过）。`skipped` 不是执行证据：功能条目的「跳过」、API/UI 运行里因用例未启用、前置失败未继续或运行停止而未开始的用例一律留在「未执行」，不计入失败。三块均满足 `已执行 + 未执行 = 总数` 与 `通过 + 失败 = 已执行`。

Control Plane 启动时注册每日统计任务，每分钟检查一次，在北京时间（Asia/Shanghai）23:55 后采集当天快照，只处理开始时间已到、结束时间未到的迭代。未开始和已完成的迭代不自动更新，仍可手动刷新。多个服务实例通过迭代行锁串行化写入，以当天快照更新时间避免重复采集；当天 23:55 前的手动快照会在定时时点重新统计。

单个迭代失败不影响其他迭代，当天午夜前下一轮重试。服务在 23:55～24:00 启动时会补跑当天任务；错过整段时间不以当前数据补造历史快照。部署后需重启 Control Plane 才会加载任务。回归覆盖 `test_sprint_metrics_scheduler.py` 和 `test_sprint_daily_metrics_service.py`。

## 测试

检查与测试入口统一见[命令矩阵](../commands.md#control-plane)。`scripts/check.py`
依次检查 Ruff、格式、全源码类型和完整测试，可通过 `--tests tests/<file>.py`
选择关联回归，或 `--static-only` 仅执行静态检查。共享测试准备代码集中到
`tests/support/`，新增共享夹具不放在 `test_*.py` 中供其他模块导入。
整改已于 2026-11-18 收口，方案与实施记录已归档删除；
模拟测试不替代真实 MySQL、S3 或外部目录验收。

- [内置 MCP 配置](builtin-mcp.md)
- [Bug 生命周期对齐禅道](adr/0005-bug-zentao-lifecycle.md)：三个主状态、独立确认及解决方案、旧数据迁移。
- [Bug 手动推送到禅道](bug-zentao-push.md)
- [禅道 Bug 同步到平台：需求草案](bug-zentao-reverse-sync-requirements.md)：已关联 Bug 的反向更新与禅道新建 Bug 导入。

- [单用例报告查询、授权与归档](perf-report.md)
- [统一 S3 文件存储与迁移](file-storage.md)

- [Skill 文件夹与默认技能维护](../control-plane/skills.md)

- [用例推送到禅道 MCP](zentao-mcp-case-push.md)：推送规则、部分失败和连接器退出。

- [禅道/GitLab 连接的传输安全](adr/0023-external-connection-transport-security.md)：HTTPS 默认校验证书，自部署 HTTP 需显式允许，跳过校验记录 WARNING。
- [生成链多候选与唯一当前结果](adr/0024-generation-candidates-current.md)：每阶段多候选、最多一份当前内容，试生成冻结来源。
- [阶段采用是独立指针](adr/0025-independent-stage-adoption.md)：采用和导入只校验内容自身的冻结来源，上游换采用不影响下游。
- [API/UI 测试集归项目所有](adr/0027-project-owned-api-ui-test-suites.md)：需求改为可选关联，运行冻结项目、需求与迭代快照，CI 只凭测试集运行。
- [删除候选是物理删除](adr/0031-candidate-removal-is-physical-delete.md)：丢弃改为直接删除候选，派生候选保留但清除派生指针。
- [已拒绝候选可以删除](adr/0037-rejected-candidate-deletion.md)：已拒绝的非当前候选也可以物理删除，用于清理累积的已拒绝版本。

## 文件存储验收与恢复

- [联合备份、恢复与部署门槛](storage-operations.md)

- [ZenTao-MCP 手动部署](zentao-mcp-deployment.md)：已发布镜像、配置示例、直接 Compose 启动、多项目端口和网络排查。

需求分析的阶段审核及拒绝后的只读规则以控制面实现和回归测试为准。需求评审是提示性首阶段，不阻断材料整理，见 [ADR 0018](adr/0018-requirement-review-advisory.md)。性能运行冻结监控接入公开快照、首期只保留 Remote Write 写入链路，见 [ADR 0020](adr/0020-performance-remote-write-only.md)；性能测试集按用例顺序串行执行、复用单用例 Worker 协议，见 [ADR 0021](adr/0021-performance-suite-serial-execution.md)；测试集和用例不设启用状态、运行时执行全部用例，见 [ADR 0022](adr/0022-remove-performance-enabled-state.md)。

需求在线图文编辑与正文文件契约见[需求富文本正文](requirement-rich-text.md)。

- [LDAP 统一认证配置、切换与目录验收](ldap-authentication.md)。

## 资产文件导入资源预算

功能/API/UI 文件导入共用 `services/import_budget.py`。预算来自
`config/platform.example.toml` 的 `[control_plane.asset_import]`，经
`scripts/manage.py` 生成控制面配置。默认内容上限 8 MiB、列表条数上限 10000、
单字段 262144 字符、深度 32、节点数 200000，每进程最多同时处理 2 个导入。
这不是整个集群的配额；扩容时需要把进程数计入总资源预算。

三个文件导入 HTTP 入口在 FastAPI 解析 multipart 前限制请求总量，额外允许
64 KiB 封装开销，上传读取最长 60 秒。超过内容或结构预算返回 413，并发饱和返回
429，上传超时返回 408。文件按实际读取字节核验，不依赖 Content-Length 或文件元数据。
非法编码、YAML/JSON 语法或 YAML 别名返回 400；别名需先展开成普通内容。
直接传入的导入对象也会检查结构、字段长度和内容预算。

解析在线程执行，取消请求不会提前释放仍在解析的并发名额。初次访问校验后结束只读
事务，解析完成后重新检查目标与访问权限，再执行原子写入。功能用例导入先验证整批
数据再加入 session，非对象条目和非法顺序值明确报错，不再静默略过或返回 500。
其他 AI 产物的内部同步解析入口没有在此变更中套用文件导入预算。

## 测试单与执行条目查询

项目测试单和测试单执行条目列表默认 `page=1&pageSize=20`，每页最多 100 条，返回
`items/total/page/pageSize`；未传分页参数也不会返回全量。项目列表可按 `sprintId` 和
`keyword`（名称或被测版本）筛选，稳定按创建时间、内部 ID 倒序排列。

`GET /v1/test-orders/{orderId}/entries` 只返回摘要，支持 `keyword`、`status`、`onlyMine`，
按加入顺序和内部 ID 排列。`statusCounts/matchedTotal` 按关键字和“只看我”统计，
不受当前状态筛选影响；`orderTotal` 是整单数量，`mineCount` 是整单中指派给当前人的数量。
`focusEntryId` 定位编号所在页；`resume=true` 定位第一条待执行，均无匹配时使用正常窗口。
`resume=true&afterEntryId=...` 查找当前条目之后的待执行项，没有后继时
`preferredEntryId` 为空，不回绕至前面的条目。

`GET /v1/test-orders/{orderId}/entries/{entryId}` 返回包含快照和执行原因的完整详情。
`POST /v1/test-orders/{orderId}/entries/lookup` 接受至多 500 个 `caseIds`，只读取本单
匹配条目的摘要，供图谱徽标和添加用例时判断已有关系；这不是写入接口。所有入口按当前
项目读权限校验，详情还检查条目属于该测试单。错误信封保持现有契约，参数错误为 400。

迁移 0048 回填冻结快照的 `step_count`，摘要不为步骤数读取 JSON 正文，并增加分页
组合索引。新增/重测条目随快照创建步骤数，原用例后续修改不会改变它。旧快照保留，
降级可以删除可重算的计数与索引。前后端需要一起升级：工作台、图谱、重测来源及 Bug
关联下拉都采用新分页/详情/查找接口，旧版前端不能继续把一页当作全集。内部重测复制
和明确图谱输入组装仍使用完整数据，不受列表分页限制。

### Worker 租约后台回收

AI/API/UI 任务领取只领取待执行任务，不附带处理过期积压。应用现有生命周期监控器在
启动后立即扫描，之后每轮结束等待5秒；每个任务域每轮最多5个批次，每批最多处理100条，
各批使用独立事务。某个域失败会记录不含业务载荷的异常类型，其他域继续，下一轮重试。
所有控制面进程都可运行监控器，不依赖在线 Worker 或单机内存中的任务清单。

迁移0049增加 `(domain,status,lease_expires_at,id)` 索引。AI/API/UI 先无锁发现最多500个
过期候选，再按主键分批 `SKIP LOCKED` 并复查状态和到期时间；MySQL 的主键提示避免优化器
把锁定查询退化为全表扫描。候选阶段后的续租不会被误回收。已过期的执行回传仍被拒绝；
AI旧attempt不能终止新attempt。集成任务沿用原领取代次和未知写入账本，不自动重发未决写入。

升级保留应用 lifespan 后台任务；停掉全部控制面进程期间不回收，重启后继续处理数据库中
的过期状态。回退应用时可保留0049索引；降级0049只删除索引，不修改任务、回执或业务状态。

- [单用例执行图解实现](test-order-case-visualization-design.md)。

## 控制面进程角色

默认启动为 `combined`，HTTP 和后台任务在同一进程内运行。现有 Compose 和 Helm 不传角色时行为不变。多副本部署可用同一镜像和配置分开启动，先完成数据库初始化，再启动以下两种进程。

```bash
mtx-control-plane --config config/local.toml --role scheduler
mtx-control-plane --config config/local.toml --role api
```

- `api` 初始化管理员并服务 HTTP，可按访问量扩容。它不运行定时任务。
- `scheduler` 不监听 HTTP。它负责 LDAP 同步、每日指标、文件清理、租约回收、调试恢复，以及启用 S3 时的性能报告归档。使用独立进程监督和自动重启，MySQL 可部署多个候选副本，禁用镜像默认 HTTP 探针。SIGTERM 会取消并等待后台循环退出。
- 切换时先启动调度进程并检查启动日志中的任务名单，再将所有 Web 副本改为 `api`。回滚先恢复 `combined`，再停止调度进程。切换期间可能短时重叠，现有锁和租约仍生效。只有独立调度进程参加选主，长期混用会重复扫描。只运行 `api` 会失去后台回收与归档。

AI、API、UI 和性能任务首次领取提交后，`testing_agent.worker_protocol` 输出 `worker_queue_wait_ms` JSON 日志。按 `domain` 聚合 `value` 计算等待时间分位数，单位为毫秒。`task_id` 和 `run_id` 只用于排障检索，不作为指标标签。领取重放不重复采样。该指标不含尚未领取的积压任务，也不含独立集成队列。


## 运行治理

HTTP 入口放在 `modules/<业务域>/`，每个目录包含路由和处理器。身份与项目归属 `identity`、`projects`，需求与生成归属 `requirements`、`generation`，资产和外部连接归属 `assets`、`connections`。测试执行按 `api_testing`、`ui_testing`、`performance`、`execution` 组织，集成、报告、Worker 协议和管理员运行中心分别归属 `integration`、`reporting`、`workers`、`operations`。领域规则、服务、数据访问、模型、协议及装配依赖仍在各自独立目录，跨域调用不能依赖另一个处理器。

管理员从 Studio 头像菜单进入「运行中心」。`GET /v1/admin/runtime` 展示五个任务域的排队和在途数量、未知结果、最近 100 个任务和最近登记的 500 条节点记录。在线表示最近 90 秒内有轮询或在途任务心跳，重复轮询的登记时间最多每 15 秒写一次。节点按域和 Worker ID 定位，统一 API/UI 领取会登记两行。更换节点标识需要重新设置标签。排空仅阻止新领取，原领取仍须按协议心跳、回传和核对。

`PUT /v1/admin/runtime/nodes` 修改标签与排空状态，`PUT /v1/admin/runtime/policies` 按项目和任务域设置所需标签及同时在途任务数。默认不限。标签须精确匹配，无匹配节点的任务继续等待。上限为零且标签为空时移除规则。节点登记、标签和配额均不替代任务授权。见 [ADR 0067](adr/0067-runtime-control.md)。

独立调度进程在同一 MySQL 主库按库名持有命名锁，锁连接不进入连接池。候选每 3 秒尝试一次，主实例每 3 秒检查持有权，检查超时 5 秒。连接失效时停止本地循环并重新参选。故障发现期间可能短暂重叠，业务行锁、归档代次和集成写入许可仍生效。SQLite 只支持单实例。不能使用按语句切换后端连接的数据库代理。

设置 `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` 为完整 OTLP HTTP traces 地址后，通过控制面启动命令启用导出。入口接受 W3C traceparent，入队保存追踪上下文。领取、快照和结果请求关联原任务追踪，使用链接定位对应 HTTP 请求。运行中心显示追踪编号，采集不包括原始请求体、文件内容、凭据、模型提示词或外部执行器内部调用。未配置时不发送追踪数据。
