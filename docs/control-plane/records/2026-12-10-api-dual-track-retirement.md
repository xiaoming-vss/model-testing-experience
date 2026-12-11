# 事项 51 A 接口配置切换与旧写入口退役

- 日期：2026-12-10
- 状态：控制面实施记录
- 负责人：control-plane maintainer
- 来源：事项 51 的 BE-11、BE-15，基线 `3200e97f7a848cd730690f9a597198d18afeafa7`
- 关联：[ADR 0054](../adr/0054-retire-api-dual-track.md)、[统一接口配置](../api-interface-config-contract.md)、[旧匹配与历史恢复](../api-interface-match-contract.md)

## Studio 交接

- API 泳道始终展示 `interface_config`。统一工作台使用 `GET /current` 的 `capabilities`、`legacySourceState`、`autoCaptureBlockedReason` 和 `active`。无任务时 `currentToken=uninitialized`。多历史来源提示选择来源或显式创建空白。已采用清单的继续派发按原采用令牌和尝试身份操作。
- 在同一阶段前缀 `/v1/requirements/{requirementId}/generation/api/stages/interface_config` 使用 `GET /legacy-sources?page=1&pageSize=20`，结果包含 `items,total,page,pageSize`。手工来源用 `kind=manual_task,taskId`，确认来源用 `kind=confirmed_match,confirmationId`。把该项 `seedToken` 作为 `expectedSeedToken` 提交到 `legacySource`。不存在或跨需求返回 404，权限不足返回 403，令牌失配返回 409 `concurrent_change`。
- `POST /candidates` 带 `requestId,interfaceIds:[]` 建立空白，或用 `legacySource` 复制来源。用 `POST /candidate-run` 发送本人已选的 `connectionId`、`requestId` 和精确的 `base` 或 `retryAttemptId`。多历史且无采用时，隐式空基准返回 409 `ambiguous_legacy_source`。在途冲突返回 409 `stage_active` 并按匹配类型附 `attemptId` 或 `legacyMatchRunId`。捕获完成按精确尝试和候选身份定位，支持零命中的空清单、冻结命中摘引及重匹配后返回原候选。
- 去除 `ApiGenerationSourcePanel` 中降级到旧配置页面的逻辑、`RequirementDesignWorkspace` 和配置 modal 的旧 API 接口选择写入、旧匹配 modal 的启动、改选择、确认及场景刷新调用。通用功能、需求分析和 UI 设计配置及历史 GET 仍有效。
- 保留旧匹配 `GET /runs/latest` 与 `GET /runs/{runId}`、精确提取和导入回执的加载与渲染。保留 `useApiMatchExtraction`、`ApiMatchArtifactSource` 和 `ApiMatchImportHistory` 所用的历史读取。仅已确认且有最近失败、取消或错误提取时提供原范围重试。提交 `confirmationId`、`failedAttemptId`、新请求 UUID 和当前操作者选定的模型连接。重放本次重试使用同一 UUID。

## 响应与消费核对

- 控制面使用响应模型投影新的当前状态和历史分页，已删除路由由 HTTP 路由层处理。通用配置含旧 `interfaceIds` 时请求校验返回 400。普通新提取要求采用过的统一清单，否则返回 400 `pending_upstream`。现存旧手工提取的请求重放早于新写门槛，选中的历史下游依据已保存快照核验。
- AI Worker 保持 `api_interface_capture/1.0`、`mtx-capture-api-interfaces`、旧 `api_interface_match/1.0`、`mtx-match-api-interfaces` 和 `api_match_context/1.0`。在途 Worker 快照、租约、事件和结果形状继续使用原协议。正式 API/UI Worker 消费的执行协议保持原有契约。
- 历史回执和产物从原身份读取，旧任务接口列只供历史投影和显式种子使用。已有选择、确认、导入与任务数据留在原结构。没有 Alembic 变更。部署样例打开手工统一配置，两个自动能力开关保持关闭。关闭统一开关时，历史读取、原幂等重放与既有采用下游继续可用。

## 本地验证

工作分支为 `xiaoming-vss/item51-a-retire-api-dual-track`。控制面使用 CPython 3.12.14、uv 0.12.5 和锁定的 dev 依赖，`APP_CONF` 指向隔离配置，常规测试使用 SQLite。CPU 并行使用 12 个 pytest-xdist worker 和 `worksteal`，避免长场景文件独占一个执行槽。真实数据库专项使用一次性 Docker MySQL 8.4.11、`REPEATABLE-READ`、`utf8mb4_0900_ai_ci` 和空的测试库，串行运行。GitLab、模型与对象存储的工作流证据来自夹具。

| 检查 | 结果 |
| --- | --- |
| 控制面 `uv run --locked --extra dev python scripts/check.py --static-only` | Ruff lint 和 991 个文件的格式检查通过，mypy 检查 661 个模块无错误 |
| 控制面定向 `pytest -m 'not mysql'`，包括设计、候选端到端、冻结根及项目写锁模块 | 154 通过 |
| 控制面快速门禁 `pytest -m 'not mysql and not live'` | 2121 通过，1 跳过，另有 3 个通过的子测试。跳过项需要独立的 S3 验收环境 |
| 控制面默认全量 `pytest -q -rs` | 2121 通过，270 跳过，另有 3 个通过的子测试。跳过项需要真实 MySQL、对象存储或独立 S3 验收环境 |
| 控制面真实 MySQL 定向 `pytest -m mysql` | 91 通过、145 筛除。覆盖需求设计与配置、历史确认及冻结下游、配置采用与续跑、生成根、项目锁序、单基线初始化与注释 |
| 已知的 MySQL 报告并发用例 `test_new_auxiliary_tasks_for_different_objects_run_in_parallel[report]` | 当前分支、独立解包的指定基线各失败 1 项。两次均为一笔提交成功，另一笔在并发屏障返回 `TimeoutError`。本次变更未涉及报告任务锁序 |
| 根 `python3 -m unittest discover -s tests -v` | 93 项中 88 通过、4 跳过、1 失败。失败为 `traceable_test_points.py` 的 AI Worker 契约副本漂移，独立解包指定基线复现同一项 |
| `python3 scripts/manage.py compose config --quiet`、`helm lint` 和 `python3 scripts/check_k8s_config.py` | 通过。K8s 示例有四条已有超级管理员占位配置提示 |
| `python3 scripts/check_docs.py` | 编号、相对链接和 ADR 检查通过。完整检查的四条历史源路径诊断与独立基线输出相同 |

Studio 及共享环境的运行验收由合入方进行。本阶段未对共享控制面、数据库、Worker 或 Skill Store 发布变更。

## R1 复核与修复

本轮基线为 `2512fc1c8f053f8f8403fd32fa631c70881d25bf`。旧隐式捕获保留切换前的绑定手工任务优先规则和当前确认判定。真实 Worker HTTP 领取和完成夹具验证了无 `knownBase`、无 `baseRef` 且另有未绑定手工任务的在途快照，结果发布一个准确的清单候选。相同需求的新无基准请求仍返回 409。事项 50 的模型选择连接、精确尝试重试、零命中及采用续跑沿用原契约。

概览和精确尝试共享公开状态投影。Worker 原始诊断保留在执行记录，项目读接口使用固定公开提示。取消状态显示为可重试失败，保留 `failureRunId` 和与精确读取一致的 `errorCode`。回归包含空槽、已有草稿、已采用清单和目录查询失败。Studio 已收到新增可选 `errorCode` 和状态语义通知。[端到端用例](../../../apps/control-plane/tests/test_generation_candidate_workflow_e2e_api.py)

复跑使用 CPython 3.12.14、uv 0.12.5 和锁定依赖。隔离 SQLite 定向 262 通过，含事项 50 的现有工作流。快速门禁用 12 个 pytest-xdist worker 和 `worksteal` 执行，共 2127 通过、1 跳过，另有 3 个子测试通过。跳过项需要独立 S3 端点。真实 MySQL 8.4.11 定向 97 通过、151 筛除，使用一次性测试库，运行结束后清理容器。Ruff lint、991 个文件的格式检查和 661 个模块的 mypy 通过。文档相对链接、ADR 和迁移引用检查通过，完整检查的四条历史路径诊断与原实施基线完全相同。文档核对使用基线归档叠加本轮后端文档，以隔离并行 Studio 改动。

## R2 同秒顺序

基线为 `2ffa057e25549827e447f814464fcca889640c48`。MySQL 将捕获结束与配置写入时间截到秒。修复前的同秒定向复现中，取消后采用与取消后编辑均误报 `failed`，逆序两项通过。修复后同一回归通过 HTTP 配置写入和已领取 Worker 的真实完成事件，覆盖两个数据库、采用和编辑的两种顺序。配置写入在后时清除概览的失败标识，捕获失败在后时概览保持精确失败身份。原尝试始终可精确读取。

成功操作在当前配置槽位已有 JSON 中记录当时最新捕获的失败尝试 ID，捕获仍按已有 `attempt_no` 确定最新身份。配置事务和 Worker 完成使用同一项目父锁。配置写入在原事务内对捕获尝试使用当前锁定读取，以与后台租约截止串行。重复请求无需更新标记。未记录顺序的历史槽位沿用时间比较，同秒保留失败，后续配置写入建立明确次序。协议字段和数据库结构沿用现状。

控制面使用原锁定环境 CPython 3.12.14 和 uv 0.12.5。修复后的聚焦组合 24 通过、171 筛除，包含 R1 三项回归及事项 48/50 的相关接口用例。Ruff lint、991 个文件的格式检查和 661 个模块的 mypy 通过。[HTTP 回归入口](../../../apps/control-plane/tests/test_generation_candidate_workflow_e2e_api.py)

真实 MySQL 8.4.11 专项 101 通过、155 筛除，使用 `REPEATABLE-READ` 和 `utf8mb4_0900_ai_ci` 的一次性测试库。指定隔离 `APP_CONF` 和 `CONTROL_PLANE_TEST_DATABASE_URL` 后，可在控制面目录运行 `uv run --locked --extra dev pytest -q tests/test_generation_candidate_workflow_e2e_api.py -k orders_same_second` 复验两种数据库的八个顺序用例。文档链接、ADR 和迁移引用检查通过，完整文档检查与原基线有相同的四条历史路径诊断。

快速门禁使用 `pytest -q -rs -m 'not mysql and not live' -n 12 --dist worksteal`，2131 通过、1 跳过，另有 3 个子测试通过。跳过项需要独立 S3 端点。一次性 MySQL 容器已清理。

## 历史种子精确运行身份

2026-12-11 从 `a03e60e6` 补充浏览器契约。分页 `items[]` 和唯一 `legacySeed` 均提供 `runId`。手工种子返回 `null`，确认种子返回该确认绑定的持久化运行 ID。Studio 用 `runId` 精确读取所选确认的运行，用 `confirmationId` 与精确运行中对应的失败提取尝试 ID 恢复原范围。现有最新运行查询用于发现历史。`legacyMatchRunId` 保持原有占用和可恢复状态语义。

端到端回归在 SQLite 和 MySQL 上建立已确认的 A 与 B，验证最新指针为 B 时仍可从种子精确读取及重试 A。用例同时覆盖分页、唯一种子、手工空值、项目读权限、跨需求访问、混用 B 的失败尝试以及重试回执重放。种子令牌、写请求及数据库结构保持原样。

隔离定向 10 通过、187 筛除，其中 SQLite 6 项，一次性 MySQL 8.4.11（`REPEATABLE-READ`）4 项。快速门禁 2132 通过、1 跳过，另有 3 个子测试通过。跳过项需要独立 S3 端点。Ruff lint、991 个文件的格式检查及 661 个模块的 mypy 通过。文档结构检查通过，完整文档检查的四条诊断与原基线一致。测试容器已清理。

## 精确候选空捕获来源

2026-12-11 从 `7ed2bfe3` 补充 Studio R2 契约。精确候选详情返回可选的 `emptyFromCapture`。只有接口清单确实为空、详情版本对应候选的成功本地生成尝试、且冻结的捕获尝试有发布该候选的持久化回执时才返回 `true`。旧候选使用其自身的发布身份，后续捕获不会改变这一判定。原地编辑、派生、手工空建和无法核实来源的旧记录省略字段。现有权限检查和请求、存储结构适用，不需要迁移。已通知 Studio 只消费显式的 `true`。

HTTP 回归经由真实控制面 Worker 领取和完成处理发布空候选 A，完成有命中的捕获 B 后再次读取 A，并验证 B 原地清空、A 派生和手工空建的详情。[端到端用例](../../../apps/control-plane/tests/test_generation_candidate_workflow_e2e_api.py)

锁定环境为 CPython 3.12.14 和 uv 0.12.5。SQLite 定向 2 通过、197 筛除。一次性 MySQL 8.4.11 使用 `REPEATABLE-READ` 与 `utf8mb4_0900_ai_ci`，定向 12 通过、187 筛除，包含新回归及捕获证据、在途兼容、终态和同秒顺序回归。测试容器已清理。在控制面目录对端到端文件执行 `pytest -k empty_capture_source`，并指定隔离 `APP_CONF` 和一次性 `CONTROL_PLANE_TEST_DATABASE_URL` 可复验两个数据库用例。

快速门禁使用 `pytest -q -rs -m 'not mysql and not live' -n 12 --dist worksteal`，2133 通过、1 跳过，另有 3 个子测试通过。跳过项需要独立 S3 端点。Ruff lint、991 个文件的格式检查及 661 个模块的 mypy 通过。文档检查在隔离基线归档中仍报告相同的四条历史路径诊断。原始输出见工作区 `.scratch/item51-a-empty-source/`。

## R5 区分零命中与排除后为空

基线为 `48a2ec86`。精确详情的 `emptyFromCapture` 现只标识真实零命中。控制面保持版本和发布身份校验，读取已验证的捕获产物以及该次冻结的目录和仓库范围，复用捕获发布的命中规则。判定发生在手工排除及当前目录变更过滤之前。原始命中仍在但最终清单为空时，字段省略。历史证据不足和手工空候选也省略该字段。已通知 Studio 在这些情况下使用中性提示，手工提示需要独立证据。数据库结构和已存记录无需改动。

端到端回归覆盖排除唯一已命中接口后按精确基准重匹配、历史捕获产物和冻结证据缺失，以及既有真实零命中 A 在捕获 B 后仍可精确读取、命中版本原地清空、派生和手工空建。[HTTP 回归入口](../../../apps/control-plane/tests/test_generation_candidate_workflow_e2e_api.py)

CPython 3.12.14、uv 0.12.5 和锁定依赖下，SQLite 定向 4 通过、199 筛除。一次性 MySQL 8.4.11 定向 15 通过、188 筛除，使用 `REPEATABLE-READ` 和 `utf8mb4_0900_ai_ci`，结束后清理容器。控制面 `pytest -q -rs -m 'not mysql and not live' -n 12 --dist worksteal` 快门禁 2135 通过、1 跳过，另有 3 个子测试通过，耗时 284.39 秒。跳过项需要独立 S3 端点。Ruff lint、991 个文件的格式检查和 661 个模块的 mypy 通过。文档检查仍报告同样的四条基线路径诊断。原始输出位于工作区 `.scratch/item51-a-r5/`。

## R6 区分未解析捕获与确认零命中

基线为 `ff925ad2`。精确详情复用已有冻结捕获尝试、已验证产物和候选发布回执。只有各被冻结的仓库查询均为 `complete` 或 `empty`，发布回执明确无警告，且与发布相同的关联判定既无有效关联也无未解析动作时，空候选详情才返回 `emptyFromCapture: true`。历史 `partial_catalog`、`direct_reference_unresolved` 和缺失证据均按通用空清单处理。已经确认的完整零命中仍可按该候选的版本精确读取。查询、数据库结构及响应形状沿用现状。

HTTP 回归覆盖仓库目录上限截断、完整目录的字面摘引被当成语义依据，以及这两种情况下缺少警告但冻结证据仍能拒绝零命中提示的边界。另以完整真实零命中、历史警告和 R5 的排除后为空作对照。[HTTP 回归入口](../../../apps/control-plane/tests/test_generation_candidate_workflow_e2e_api.py)

在 CPython 3.12.14 和 uv 0.12.5 的锁定环境中，SQLite 定向 17 通过、190 筛除，最终复跑空捕获定向 4 通过、203 筛除。一次性 MySQL 8.4.11 定向 17 通过、190 筛除。MySQL 使用 `REPEATABLE-READ` 和 `utf8mb4_0900_ai_ci`，容器已清理。两组包含事项 48/50 的精确范围与捕获用例，以及切换前在途、终态和同秒顺序回归。快门禁 `pytest -q -rs -m 'not mysql and not live' -n 12 --dist worksteal` 通过 2137 项及 3 个子测试，因缺少隔离 S3 端点跳过 1 项，耗时 268.60 秒。Ruff lint、991 个文件的格式检查和 661 个模块的 mypy 通过。隔离归档的文档检查四条诊断与基线一致。原始日志见工作区 `.scratch/item51-a-r6/`。

## R7 保留未执行比较的不确定性

基线为 `510c45d5`。真实纯捕获 Worker 会跳过无结构化引用且使用字面摘引的动作，回传的空评估可能与已执行比较的零命中具有相同形状。精确详情复用字面证据判定和该次冻结目录，根据已验证产物的动作来源块检查可核实的非字面摘引。产物缺少动作与摘引的精确关联，若动作的来源块内有字面摘引或缺少对应证据，详情使用中性空清单。非字面摘引实际执行比较但无匹配的结果仍返回 `emptyFromCapture: true`。发布、查询、Worker 协议和数据库结构沿用现状。

定向用例覆盖独立评审的真实 Worker 执行器加模拟模型，分别断言仅材料分析与同时执行材料分析及候选比较的实际阶段。两类产物均经控制面 HTTP 完成和精确详情读取。回归同时覆盖排除后为空、未解析、历史证据缺失和旧候选的精确身份。

在 CPython 3.12.14 和 uv 0.12.5 的锁定环境中，SQLite 定向 19 通过、192 筛除，一次性 MySQL 8.4.11（`REPEATABLE-READ`、`utf8mb4_0900_ai_ci`，容器已清理）定向 19 通过、192 筛除；快门禁 `pytest -q -rs -m 'not mysql and not live' -n 12 --dist worksteal` 通过 2137 项及 3 个子测试，因缺少隔离 S3 端点跳过 1 项，耗时 261.87 秒。Ruff lint、991 个文件的格式检查和 661 个模块的 mypy 通过。文档检查的四条历史路径诊断与基线一致。原始日志见工作区 `.scratch/item51-a-r7/`。
