# 数据库结构描述

控制面数据库保存项目、迭代、需求、正式测试资产、AI 候选及审核记录、测试执行结果、个人授权、文件元数据、Bug 处理历史、账号登录限流记录和独立集成执行账本。

MySQL 8.4 没有库级 `COMMENT` 属性，库的用途在本文说明；表和字段的业务含义使用原生 `COMMENT` 保存。注释由 `src/testing_agent/models/` 内的 SQLAlchemy `__table_args__["comment"]` 和 `mapped_column(comment=...)` 定义，可被数据库管理工具及 `information_schema` 读取。

在数据库连接中查询：

```sql
SELECT TABLE_NAME, TABLE_COMMENT
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = DATABASE() AND TABLE_TYPE = 'BASE TABLE'
ORDER BY TABLE_NAME;

SELECT TABLE_NAME, COLUMN_NAME, COLUMN_TYPE, COLUMN_COMMENT
FROM information_schema.COLUMNS
WHERE TABLE_SCHEMA = DATABASE()
ORDER BY TABLE_NAME, ORDINAL_POSITION;
```

## 预发布阶段单一基线

`Base.metadata` 是唯一结构来源，`alembic/versions/20261103_0001_v1_baseline.py` 是当前唯一迁移，创建全部业务表和 `alembic_version`。第一版正式发布前，表、字段、约束、索引、默认值和注释变更直接修改该 baseline 并同步模型，不新增 update 迁移；迁移链始终保持单一 revision。空库初始化应用完整基线。已有同 revision 的 MySQL 可按[部署流程](../deployment.md#已盖戳-mysql-的测试数据结构同步)补齐测试数据结构。downgrade 仅用于空库测试往返，按依赖逆序删除全部表。

第一版正式发布时冻结 baseline；发布之后的结构变更才改为新增迁移，不能改写已发布的基线。新增表或字段时，在模型定义旁填写业务含义，并随结构变更一起落库；说明应包含必要的单位、状态值、标识归属、快照用途和历史兼容约定，个人凭据的说明必须与实际存储方式一致。`description` 等业务列保存业务内容，其列注释解释该列本身的用途。

`tests/test_initial_schema_migration.py` 验证预发布阶段只有唯一 baseline，以及空库升级、降级与再次升级；`tests/test_schema_comments.py` 验证模型注释完整性及真实 MySQL 注释与模型一致；`tests/test_mysql_initialization.py` 在明确指定的空、可丢弃测试库（库名必须以 `_test` 结尾）验证 MySQL 初始化和结构与模型一致。SQLite 不支持持久化表和字段注释，结构断言只覆盖表和字段。

本地开发库 `testing-agent-control-plane-b` 若仍指向已移除的旧 revision，须先确认结构与当前 baseline 零差异且行数不变，再使用一次性 `alembic stamp --purge 20261103_0001` 写入版本号。旧 revision 无法直接执行 `alembic upgrade head`，可丢弃开发库也可重新初始化。详见[部署说明](../deployment.md#本地已有库的一次性-stamp)。

### 节点与调度策略

`worker_nodes` 按任务域和节点 ID 保存最近声明的能力、轮询时间、管理员标签和排空开关。`project_dispatch` 按项目和任务域保存所需标签及并发上限。任务的来源项目在入队时写入 `worker_tasks.project_id`，并通过 `idx_worker_project_active` 查询在途数。两类队列的 `traceparent` 保存可选 W3C 追踪上下文，不参与授权。见 [ADR 0067](adr/0067-runtime-control.md)。

首次初始化仍执行单一基线。已有库按下面的统一命令补齐。项目删除时外键级联移除项目策略，历史任务归属保持不变。项目并发上限限定为 0 到 10000，性能运行版本至少为 1、耗时非负。参见 [ADR 0068](adr/0068-database-governance.md)。

### 数据库治理和恢复

在仓库根目录运行，目标来自本机配置。发布前先排空任务并停写，备份数据库和对象存储，在隔离副本演练。确认当前 revision 为 `20261103_0001`。检查输出可归档到维护工单，包含对象名及计数，不输出连接配置、业务行或 SQL。完整性扫描会读取所有历史归档，安排在维护窗口。

```bash
python3 scripts/manage.py db indexes
python3 scripts/manage.py db check
python3 scripts/manage.py db diff
python3 scripts/manage.py db plan
python3 scripts/manage.py db integrity
python3 scripts/manage.py db sync --apply
python3 scripts/manage.py db check
python3 scripts/manage.py db verify-restore
```

- `indexes` 输出模型的主键、唯一键、外键和显式索引列顺序。外键不代表一定需要另建索引。检查覆盖全部模型的 Alembic 差异和主键、CHECK 定义。存在差异时 `check` 返回非零，`diff`、`plan` 与未加 `--apply` 的 `sync` 展示差异及阻断项。
- `integrity` 核对已有结构上的外键、重复唯一键、CHECK、归档标志与内容校验和。孤立策略需人工确认原项目及处置方式，不自动删除。遇到阻断项先修正，历史测试数据缺项按[部署说明](../deployment.md#已盖戳-mysql-的测试数据结构同步)处理。
- `sync --apply` 取得 MySQL 命名锁，预检后仅补齐[七张 Agent 表](#agent-授权与审计)、调度表、任务归属和追踪字段、能力说明、历史归档表及标志、缺失的普通索引、项目策略外键和 CHECK。不会猜测历史任务归属。DDL 逐步提交，中断后保持停写重新核对并补齐，必要时从备份恢复。禁止基线降级修复已有库。
- 备份恢复到独立空库和空桶后自动核对结构、完整性及压缩详情。保留外部写入隔离。正式恢复前还需在目标配置执行 `verify-restore`，确认结构和数据均通过，核对业务抽样。该命令本身不会创建或覆盖备份。

### 历史运行详情与节点清理

```bash
python3 scripts/manage.py db archive --days 90 --batch 100
python3 scripts/manage.py db restore-history --batch 100
python3 scripts/manage.py db prune-nodes --days 30 --batch 100
```

三条命令默认预览，确认备份可用、停写后加 `--apply` 执行一批。每表每批 1 到 500 行，按主键处理，跳过已锁记录，重复至预览为零。保留期按 UTC 完成时间计算。还原按归档标记选取，不按时间过滤。压缩详情与父行同事务写入，异常整批回滚。单条原文上限 64 MiB，实际批量还需考虑内存和 MySQL 包大小。还原拒绝覆盖新内容。

仅分离终态 API 响应、UI 单次及套件条目步骤、性能摘要和日志尾部。按父记录内部主键关联，zlib 压缩，读取时校验长度、SHA-256 和字段集合。父记录删除随之清除归档。列表不解压，详情和报告按需批量读取。保留临时调试、执行中任务、AI 记录和外部写入回执。归档在同一数据库内，不替代备份。离线节点清理保留有标签、排空中、关联在途或结果未知任务的节点。

### 数据库观测

系统管理员在 Studio 运行中心打开“数据库”。当前服务进程累计执行、错误和慢查询（至少 500 ms），最近 2048 次游标执行计算 P95 与 P99。连接池展示在用、常驻大小和溢出。行锁与死锁计数来自 MySQL 实例。累计死锁读取已启用的 `INFORMATION_SCHEMA.INNODB_METRICS.lock_deadlocks` 计数，权限不足或指标不可用时显示“—”，不能当作零。容量前十来自当前库，行数为估计值。跨进程汇总可配置 `OTEL_EXPORTER_OTLP_METRICS_ENDPOINT` 接收 `db.client.operation.duration`（秒），追踪使用 `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`。只上报操作种类、慢查询及失败标记。维持单主读写，未启用副本路由。

### 持续维护与诊断

- 在根目录运行 `python3 scripts/manage.py db diagnose`。实例连接峰值、累计等待、死锁和慢查询包括其他库；语句摘要按当前库累计执行时间排序，返回摘要编号、执行次数、检查行数及耗时，不打印原 SQL 或绑定值。最近死锁只返回归属及匹配当前模型的表名。缺少观测权限时相应项目为 null，不能当作零。实例慢查询阈值和运行中心的 500 毫秒口径各自独立。
- 连接池容量按进程计算。使用最近归还的连接，借出时预检。默认最多等待 10 秒，连接使用满 1800 秒后在下次借出时回收。通过统一配置 `control_plane.data.db.user.pool_timeout_seconds` 和 `pool_recycle_seconds` 调整。容量由 `pool_size`、`max_overflow` 决定，需为其他客户端、维护和独立调度预留连接。
- 领取回执表使用 `ix_claim_receipts_retention(created_at, claim_key)` 扫描过期行。仅在本批有余量时关联已归档任务。后台每轮先清理一批，满批时最多再清理四批领取回执，每批独立提交并受 `maintenance_batch_size` 限制。保留窗口内未归档的领取回执和所有外部操作证据。
- 文件清理器在最终删除文件登记的同一事务内移除对应的已完成发布记录。临时上传区清理、存储删除失败或过期的清理回执不会移除发布记录。未确认结束的写入仍由核验清理器巡检。
- 恢复节点前运行 `python3 scripts/manage.py db retire-debug --days 7 --batch 50` 预览。确认备份及待清退数量后加 `--apply`，每个域最多处理一批。仅取消任务与运行均已超龄、均为 pending、从未领取、无心跳和租约的 API/UI 临时调试。先锁任务再锁运行，跳过竞争行。既有清理器会投递并移除终态临时记录。此操作不加入每日归档；普通手动任务、集合、套件和外部集成不受影响。
- 定时备份、隔离演练和在线归档参见[存储运维](storage-operations.md#本机定时维护)。

### 索引与审核字段

- 软件仓库的项目内名称查重和查询共用唯一键 `(project_id, name)`。每日指标按迭代和日期读取，共用唯一键 `(sprint_id, snapshot_date)`。
- API 集合、UI 测试集和性能测试集的运行条目按父运行标识及 `order_no` 建立联合索引，兼顾外键查找和顺序读取。
- 项目共享的禅道绑定按本地项目读取，远端项目查重按实例区分。创建者和个人连接标识仅供追溯，不作为绑定归属索引。
- 已执行同一基线的数据库不会自动删除旧索引或 `ai_generation_attempts` 上的 `review_status`、`reviewer_user_id`、`reviewed_at`、`review_comment`。旧列均可为空，现有库可保留原值。空库初始化直接使用精简后的结构。

## Agent 授权与审计

[ADR 0073](adr/0073-agent-pilot.md) 在唯一预发布基线中增加四张表。[授权模型](../../apps/control-plane/src/testing_agent/models/agent.py)使用 UTC 时间。agent_device_requests 存设备申请和短码摘要，通过条件更新防止重复兑换。agent_grants 保存凭据摘要、账号令牌版本和撤销时间。agent_grant_actions 的授权、项目、操作三列联合唯一，项目物理删除时清除权限。agent_audit_events 仅保存事件编号、用户与授权编号、操作、结果和时间，保留 90 天。读接口按截止时间过滤，后台任务每小时清理过期审计、设备申请和旧限流记录。设备申请和短码查询使用独立的登录计数命名空间。

[ADR 0078](adr/0078-agent-platform-generation.md) 增加第五张表 agent_generation_runs。attempt_id 是主键并引用 ai_generation_attempts.id，grant_id 引用 agent_grants.grant_id。两者均级联删除。只在 Agent 新建任务的事务中记录原授权，禁止从账号或旧任务推断归属。旧库先预览并显式补建，原有授权不增加权限。[外部提交](adr/0079-agent-external-generation.md)复用同一归属表，在校验成功后记录尝试和候选。尝试无 Worker 任务编号，输入快照的 external 字段记录原授权、Skill、规则摘要和提交内容摘要。

[ADR 0080](adr/0080-agent-candidate-self-check.md) 增加第六张表 agent_candidate_checks。snapshot_id 为主键，candidate_id 外键随候选删除。report 和 answers 保存提交用户、授权、时间及自检内容。child_id 在修订提交事务中写入，防止同一快照重复派生。修订尝试的 external 记录轮次、父版本及本次问答。自检内容随候选保留，与 90 天的授权操作审计分别管理。

[ADR 0082](adr/0082-agent-resource-creation.md) 增加第七张表 agent_creation_receipts。grant_id 和 request_id 构成联合主键，随授权物理删除级联清理。binding 存储请求绑定摘要，resource_id 指向首次创建结果，保留已删除资源的编号以防重放。预览不写回执。

## LDAP 身份与认证切换

- `users.auth_source`：`local` / `ldap`，本地账号为 `local`；`external_id` 为可空的规范 UUID 文本，本地账号使用 NULL。两列组合唯一，阻止同一目录身份关联多个账号。`status` 包含 `pending_ldap`，普通业务鉴权仅允许 `active`。
- `login_rate_limits.auth_method`：`local` / `ldap`；唯一键为认证方式、用户名与 IP，防止 LDAP 同名失败锁住管理员本地入口。
- `auth_runtime` 是主键为 1 的单例。`mode`、`fingerprint`、`generation` 记录已完成的认证配置切换；`changed_at` 为切换时间；`reconcile_owner`、`reconcile_until` 协调对账租约。配置摘要不公开给浏览器，不替代配置源。

账号状态转换与会话撤销由显式切换事务执行，不由迁移或每次启动重复执行。写事务按运行状态行、用户行的顺序加锁，目录网络调用不持有用户写锁。恢复、回退及部署步骤见 [LDAP 统一认证](ldap-authentication.md)。

## UI 环境变量

- `api_environments.kind`：`api` / `ui` / `perf`，默认 `api`；唯一约束为 `(project_id, kind, name)`，不同类环境可以同名。性能运行要求所选环境 `kind="perf"`。
- `api_environment_vars.var_key`：MySQL 下使用 `utf8mb4_bin`，变量引用区分大小写；唯一索引为 `(environment_id, var_key)`。
- `ui_test_case_runs`、`ui_test_suite_runs`：包含 `environment_id`、`environment_name`（名称快照）、`used_variables_json`、`variable_writes_json` 与加密的 `private_payload`。

表名保留 `api_` 前缀，因为改名会牵动 API 自动化的全部代码。运行协议与隐私规则见 [UI 环境变量与后置提取](ui-environment-variables.md)。

## API/UI 测试集归属与运行快照

- `api_collections`：项目级测试资产。`project_id` 非空并决定权限、生命周期和名称唯一性，唯一约束为 `(project_id, name)`；`requirement_id` 可空，只表示来源需求或可选关联，外键 `ON DELETE SET NULL`。接收过正式生成导入的测试集以非空 `effective_import_id` 标记，不允许清空或更换需求；手工测试集可以自由关联和解除。需求删除时测试集自动转为项目级，项目删除前必须先删除测试集。
- `ui_test_cases`：项目级 UI 用例库，项目内名称唯一。删除来源需求或软件仓库时对应外键置空，项目删除前须先清理用例。生成回执以 `ui_case_library` 和项目 ID 标识目标。
- `ui_case_function_links`：同项目 UI 用例与功能用例的多对多绑定。每对用例唯一，记录覆盖程度、来源、限制说明、上游摘要和复核时间。删除任一端同步清理绑定。
- `ui_test_suites`：项目内名称唯一的执行配置，按 `ui_test_suite_items` 中的顺序和启停状态引用库中用例。同一用例在一个测试集内只能出现一次。删除测试集只清理引用和测试集运行历史，独立调试的 `ui_test_case_runs.suite_id` 为空。详见 [ADR 0094](adr/0094-ui-case-library-and-coverage-bindings.md)。
- `api_collection_runs`、`api_case_runs`、`ui_test_suite_runs`、`ui_test_case_runs`：运行创建时冻结 `project_id`、可空 `requirement_id`、`requirement_name`、可空 `sprint_id`、`sprint_name` 和 `trigger_type`。权限校验、历史展示和按迭代筛选使用冻结值，不从测试集当前关联推导；未关联需求的项目级运行可以不记录需求和迭代。索引覆盖 `(project_id, sprint_id, created_at)`，供项目级运行记录筛选。

结构决策与备选方案见 [ADR 0027](adr/0027-project-owned-api-ui-test-suites.md)。

## API 用例 multipart 文件

- `api_cases.body_type` 允许 `none/json/form/multipart/raw`。`multipart` 的文本部件保存在 `body_json`，文件部件保存在 `files_json`；其他请求体类型要求 `files_json` 为空。
- `api_cases.files_json` 只保存文件部件元数据数组 `{field, fileId, filename, contentType, size, sha256}`，不保存字节；`fileId` 为空表示待绑定占位，单用例最多 10 个部件、总大小 100 MiB。
- `stored_files` 新增代码级用途 `api_case_file`，对象目录 `api-case-files`，允许任意扩展名，单文件上限 50 MiB；文件与用例的关联为 `resource_type="api_case"`、`resource_id=case_id`。替换、删除用例或离开 multipart 时，将解绑的私有文件加入到期清理。清理器按当前绑定与运行快照核对依赖，在最后一个仍可执行的相关任务结束后转为 `deleting`。

### 项目测试数据版本

- `test_data_versions` 的 `asset_id` 是资产标识，`number` 自 1 递增。该组合唯一，`file_id` 一对一关联已经核验的 `stored_files.file_id`。文件归属项目从 `stored_files.project_id` 检查。
- `stored_files` 中的资产库版本用途与资源类型为 `test_data`，资源 ID 指向资产 ID。当前用例引用继续从 API 的 `files_json`、UI 的 `steps_json.testDataFile` 和性能的 `data_files_json` 读取；历史记录中的版本不计入当前引用来源。
- `api_collection_run_items.files_snapshot` 冻结排队时的 multipart 文件部件。空数组表示 multipart 没有文件部件，空值表示旧记录或无需保存 multipart 文件部件。旧条目缺少完整材料时，在首次向 Worker 交付快照时从当时保存的用例补齐，后续取文件与重试使用该快照。`api_collection_runs.private_payload` 加密保存请求模板、初始请求和变量，历史展示 Worker 回传并脱敏的实际请求。
- 性能文件快照中的 `filename` 是脚本工作目录的文件名。选定异名版本时另存 `sourceFilename` 表示对象原文件名，`fileId` 始终标识实际准备的版本。
- 运行创建时把文件元数据冻结到 `api_case_runs.request_snapshot_json.files`（集合运行使用创建时的条目和用例快照）；运行前若仍有空 `fileId` 或文件不可用则拒绝。Worker 通过内部流式端点取文件并校验冻结的 `size/sha256`。
- 结构决策、存储与部署顺序见 [ADR 0042](adr/0042-api-case-file-upload.md)。已存在的本地开发库不会因重新执行 `alembic upgrade head` 获得基线内的新列；需手动补 `api_cases.files_json`（或重建空库后重新初始化）。

## 性能测试

性能资产和执行账本与功能执行分开：

- `perf_suites`：项目级性能测试集，保存名称和描述。`(project_id, name)` 唯一。
- `perf_cases`：测试集内的性能用例，保存 YAML 正文、版本、测试集内顺序 `order_no` 和当前数据文件元数据 `data_files_json`。`(project_id, name)` 唯一；`suite_id` 可空以兼容尚未归入测试集的历史数据，归入测试集后按 `(suite_id, order_no)` 排序；更新正文时版本递增，运行冻结 `case_version` 与 `case_yaml`。
- `perf_suite_runs`：一次性能测试集运行的父记录。冻结测试集名称、环境、监控接入快照和 `total/completed/failed/skipped` 计数；状态与 `perf_runs` 一致，本期父运行 `outcome` 固定为 `inconclusive`，不合并子运行结果做验收判定。
- `perf_suite_run_items`：父运行中的有序用例条目，保存冻结用例名称、`order_no`、条目状态和 `child_run_id`。条目状态为 `pending/queued/running/completed/failed/stopped/canceled/skipped`。
- `perf_runs`：单条用例的子运行。冻结用例、环境、监控接入和数据文件；`monitoring_snapshot_json` 保存发起时的接入名称和 Remote Write 地址，不含凭据，接入后续修改或删除不影响历史运行；`spec_json` 是脱敏公开规格，`private_payload` 是加密的完整 RunSpec（含环境秘密和 Remote Write 写凭据），`summary_json`/`result_json`/`log_tail` 保存 Worker 回传事实。状态为 `queued/running/stopping/completed/failed/stopped/canceled`，`outcome` 为 `passed/threshold_failed/inconclusive/execution_error/stopped`。索引覆盖用例最近运行、项目最近运行和按状态回收。
- `perf_run_reports`：手动运行归档队列。run_id 主键，status 和 due_at 联合索引。generation 隔离过期认领。manifest 保存不可变分片索引。运行删除后需保留清理线索，故不级联删除索引。见[报告归档](perf-report.md)。
- `monitoring_connections`：项目级 Prometheus Remote Write 接入，保存写入地址、认证类型、加密的写入凭据和启用状态。`(project_id, name)` 唯一；响应只暴露认证类型和“是否已配置凭据”。本期不保存查询地址、查询凭据或外部看板配置。
- `stored_files` 新增代码级用途 `perf_case_data`，对象目录 `perf-case-data`，只允许 CSV/JSON，单文件上限 50 MiB。文件正文只存在 S3；`perf_runs.data_files_json` 与 `perf_cases.data_files_json` 只保存 `fileId/filename/size/sha256`。
- `worker_tasks.domain` 扩展 `perf`；子运行使用 `task_type="perf_run"` 和 60 秒租约。性能领取的可空 `claim_request_id` 与任务域、Worker 标识组成唯一约束，见 [ADR 0055](adr/0055-perf-claim-request-replay.md)。通用状态列仍为 `pending/claimed/running/stopping/success/failed/canceled`。

测试集运行时，控制面在同一事务中预创建所有用例的子 `perf_runs`、父 `perf_suite_runs` 和有序条目，但只给第一条子运行写入 `worker_tasks`。子运行完成后在同一/后续事务中推进下一条，失败继续，用户停止则跳过剩余条目并把尚未开始的子运行记为 `canceled`。父运行推进有租约扫描兜底，避免完成事件丢失导致长期挂起。停止只允许触发人操作；停止单条子运行等同停止整个测试集：活动子运行收到停止请求，其余条目跳过。Worker 结果映射、停止优先和终态幂等见 [ADR 0002](../perf-worker/adr/0002-control-plane-poll-mode.md)。项目删除前必须没有性能测试集和监控接入；删除测试集会级联删除用例、子运行、父运行和任务，并把当前及历史数据文件标记为 `deleting` 交给统一存储清理。

## 正式用例失效标记

- `function_test_cases`、`api_cases`、`ui_test_cases`、`perf_cases` 统一增加 `invalidated_at DATETIME NULL` 和同名索引：空值表示有效，非空表示已失效并保存首次失效时间；恢复有效只清空该列，重复失效不刷新首次时间。
- 该列是资产生命周期标记，不是 API/UI 的 `enabled` 执行开关，也不是软删除。失效用例保留原归属和测试集引用，并继续占用原有名称/标题唯一约束；`enabled` 原值和语义不变。
- 失效用例退出新的执行与 AI 分析。既有运行、运行快照、测试单执行条目、执行结果、历史统计和已冻结的 AI 快照不受影响；删除资产仍按硬删除处理。结构决策见 [ADR 0026](adr/0026-case-invalidation-marker.md)。

## 接口库与软件仓库

- `software_repositories`：项目级软件仓库，保存名称、说明、仓库级 `base_path`、手工接口分组列表 `interface_groups_json` 和 `version`。Git 仓库以 `repository_project_id`、`repository_group_id`（所选群组来源快照）、`repository_instance_key`（匹配操作者同实例个人授权）、`repository_path`、`repository_name`、`repository_instance_url` 快照保存，创建与换绑均必选；`(project_id, name)` 唯一，删除前必须没有接口、需求关联和元素库分组。
- `api_interfaces`：接口定义，保存方法、规范化相对路径、`path_key`（路径 SHA-256）、请求头与 Path/Query 参数 JSON、请求体、单个默认成功响应、接口级 `security_json` 与文档级 `security_schemes_json`、标签、说明、版本和来源快照。接口身份由 `(software_repository_id, method, path_key)` 唯一约束确定，避免 utf8mb4 长路径索引限制；软件仓库外键为 `RESTRICT`。
- `api_interface_requirements`：接口与需求的关联表，接口外键和需求外键均 `CASCADE`，`(interface_id, requirement_id)` 唯一；迭代通过需求归属推导，不在关联表冗余保存。
- `requirement_software_repositories`：需求与软件仓库的多对多关联，保存需求级工作分支 `branch`、基线分支 `baseline_branch` 和关联人；`(requirement_id, software_repository_id)` 唯一，需求外键 `CASCADE`、软件仓库外键 `RESTRICT`。

接口删除为业务硬删除，使用统一的 `ResourceDeletion`；导入提交在单一事务内锁定软件仓库与接口行、校验来源摘要和逐项版本，并保留仅库中存在的接口。接口分组没有独立表：展示集合由 `software_repositories.interface_groups_json` 中手工创建的分组名与 `api_interfaces.tags_json` 的首个非空标签合并而成；手工分组允许为空，重命名、移除和移动同时维护分组列表与批量标签。软件仓库直接绑定 GitLab 仓库，群组仅作为个人连接下的选择范围与来源快照。结构决策见 [ADR 0013](adr/0013-software-repository-and-interface-library-api-generation.md)、[ADR 0015](adr/0015-software-repository-direct-gitlab-binding.md) 与 [ADR 0016](adr/0016-interface-library-tag-groups.md)。

## 元素库

- `ui_element_groups`：仓库级页面组与公共组。`(software_repository_id, kind, route_key)` 唯一，`route_key` 是路由模板的 SHA-256 摘要，公共组使用空路由。软件仓库外键为 `RESTRICT`。
- `ui_elements`：分组内的 UI 元素，保存作用范围、定位类型和值、参数 JSON、验证状态和乐观并发版本。`(group_id, locator_key)` 唯一，`locator_key` 是作用范围、定位方式和定位值组合的 SHA-256 摘要。分组外键为 `RESTRICT`。
- 删除软件仓库或更换其 GitLab 仓库身份前，须移除元素库分组。分组为空时可删除，公共组随第一个公共元素写入事务创建。接口及定位语法见[元素库](ui-element-library.md)。

## AI 执行、阶段尝试与历史

统一 AI 执行模型使用以下表：

- `ai_generate_tasks`：任务定义、归属、创建者和来源配置。
- `ai_executions`：一次用户或系统发起的执行身份、发起者和创建时间。
- `ai_generation_stages`：任务的稳定阶段，保存当前尝试和活动尝试；输入来源由候选内容的快照保存，不保存业务版本计数。
- `ai_generation_attempts`：阶段内的生成、修订或人工编辑尝试，保存冻结输入、输出、错误和可选执行关联；人工编辑可以没有 Worker 队列。UI 元素采集尝试可有独立的 `ui_browser_credentials` 加密字段，终止时清除。
- `ai_generate_imports` 和 `ai_generate_import_requests`：正式资产导入的自包含来源回执及幂等请求，不依赖生成任务或尝试继续存在。

完整用例每批导入在 `ai_generate_imports.source_snapshot_json` 中用 `importedKeys` 保存本批已导入的变更键，用 `historyActions` 保存历史操作明细。按 `(requirement_id, kind="function", source_candidate_id)` 汇总所有回执的键并去重，得到 `CurrentStageView.importedFunctionKeys`。旧回执中的 `functionReview` 保留供审计，仅在缺少 `importedKeys` 时只读提取值为 `"confirm"` 的键。旧 `ai_generation_review_receipts` 中的 `case_applied` 和 `case_kept` 回执仅用于历史审计。见 [ADR 0095](adr/0095-functional-selective-batch-import.md) 和 [ADR 0069](adr/0069-functional-change-list.md)。

预发布单基线包含 `requirement_generation_chains`、`ai_generation_candidates`、`ai_generation_stage_contents` 和 `ai_generation_review_receipts`，用于多候选和唯一当前内容。候选以 `(stage_id, origin_attempt_id)` 防止同一尝试重复入池，当前内容以阶段及 `(chain_id, stage)` 保证唯一，并保留空槽令牌；`source_candidate_id` 是阶段本地采用指针，采用和导入只校验该内容自身的冻结来源闭包，不要求上游阶段当前指针一致。材料、功能、API、UI 和画像候选的公开读取、派发、采用及清空入口已接入。

`api_interface_match_runs` 以 AI 匹配阶段尝试标识关联历史选择草稿和上一运行，草稿仅供回放。`api_interface_match_confirmations` 以唯一的匹配运行标识保存不可变确认范围和首提取尝试；`api_interface_match_receipts` 以需求标识和请求 UUID 保存同一发起人的事务回执。确认数据与需求及匹配运行共同清理，正式导入记录保留独立的来源及用例映射。`worker_tasks.required_capability` 为空时使用原领取规则，否则只匹配 AI 领取请求声明的能力。


`ai_generate_import_requests` 和 `ai_generate_imports` 是新导入方案的请求幂等记录及自包含目标回执。回执保存导入正文、所选上游产物、来源身份和摘要，不依赖来源候选、尝试或旧版本的外键；每个请求和正式目标的组合最多一条回执。来源审计快照不复制运行凭据、签名地址或原始提示词，但完整上游产物和导入正文仍属于项目业务数据，必须按项目权限保护。用户已确认不迁移旧生成历史，正式功能、API 和 UI 测试用例必须保留；本轮不连接或修改业务数据库。详情见[阶段记录](records/2026-11-20-generation-candidate-foundation.md)。

阶段尝试不保存 `progress_json`、`remediation` 或审核副本。运行历史根据审核回执、候选处置状态和尝试失效原因展示审核结果。稳定阶段保留 `review_status` 区分待审核与无需审核，正式导入回执独立保存审核信息。公开 AI 接口的 `runId` 是执行 ID，AI Worker 队列和回传的标识是 `attemptId`。执行身份与阶段模型的完整决策见 [ADR 0010](adr/0010-unified-ai-execution.md)，历史删除规则见[生成链文档](generation-chain.md#历史与删除)。
