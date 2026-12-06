# 需求 API 接口配置契约

浏览器基址 `/v1/requirements/{requirementId}/generation/api/stages/interface_config`，成功响应使用 `{code,message,data}`。读、编辑、运行、采用分别使用需求项目的 `read/write/execute/review` 权限，继续生成另查本人模型连接与执行权限。接口库项目列表及详情沿用现有授权接口。

## 浏览器接口

| 路由（相对基址） | 请求 | 响应 data |
| --- | --- | --- |
| GET /current | 无 | 常规当前槽位，加 `interfaceConfig`、可空 `legacySeed`、`capabilities:{unifiedEnabled,matchEnabled}`。槽位尚未分配时返回 `currentToken:"uninitialized"` |
| GET /candidates | `page,pageSize` | 通用分页，摘要追加 `interfaceCount` |
| GET /candidates/{candidateId} | 无 | 通用详情追加 `interfaceConfig,interfaceCount,editable` |
| POST /candidates | `requestId`，可选 `interfaceIds` 或 `legacySource`，可附 `addInterfaceIds,removeInterfaceIds` | 201，`{candidate,replayed}` |
| PATCH /candidates/{candidateId} | `requestId,expectedCandidateToken,expectedAttemptId` 及非空增删差量 | `{candidate,replayed}` |
| POST /candidates/{candidateId}/derive | 同 PATCH，差量可省略 | `{requestId,candidateId,snapshotId,candidateToken}` |
| POST /candidate-run | `requestId,connectionId`，可选 `base` 或 `retryAttemptId` | 202，`{requestId,attemptId,status,replayed}`，状态为 `queued` 或目录查询失败的 `failed` |
| GET /attempts/latest、/attempts/{attemptId} | 无 | `{attempt}`，latest 可为空。包含 `attemptId,status,candidateId,errorCode,errorMessage,warnings` |
| POST /adoption/check、/adoption | 通用 `action:"adopt",requestId,candidateId,expectedCandidateToken,expectedAttemptId,expectedCurrentToken`，可选 `continueAfter,connectionId` | 常规预检/采用回执。采用回执含 `contentToken,continuationAttemptId,continuationError` |

清单结构为 `{schemaVersion:"api_interface_config/1.0",interfaceIds,items}`。每行包括 `interfaceId,source,availability,name,method,path,fullPath,softwareRepositoryId,softwareRepositoryName`，按 ID 去重并同序。来源是 `automatic/manual`。不可用接口保留 ID 并返回空展示字段。库中的手动可选范围为同项目，自动范围仅为该需求有效关联仓。对未经授权的接口 ID 使用相同的不可用响应。

`base` 支持 `{kind:"current",expectedCurrentToken}`、`{kind:"candidate",candidateId,expectedCandidateToken,expectedAttemptId}` 或 `{kind:"legacy",legacySource}`。手工与确认历史种子用 `legacySeed` 中的精确 `taskId` 或 `confirmationId` 和 `seedToken`（提交字段为 `expectedSeedToken`）。旧动作草稿仍按旧协议精确寻址。历史来源不明确时客户端继续使用旧入口。读取或生成不会自动采用历史种子。

`queued/running/succeeded/empty/failed` 是匹配尝试投影。无可纳入的接口时保存 `empty`，保留基准和当前；未收录的仓库、目录版本漂移和已失效的继承项可见于 `warnings`。冻结候选可派生，新修改保存新的尝试和令牌。移除与清单一起保存。相同请求 UUID、请求体和发起人重放原回执；明确失败后用新 UUID 和 `retryAttemptId` 重试。权限回读仍生效。

典型 409 原因包括 `concurrent_change`、`request_reused`、`candidate_frozen`、`stage_active`、`interface_unavailable`，以及开关状态 `api_interface_config_disabled/api_interface_match_disabled`。统一路径有在途匹配时 `stage_active` 带该尝试 ID，旧协议在途匹配通过旧历史入口查询。未采用或空配置不能推进。采用预检通过 `blockingSources[].reason` 表达 `empty_interface_selection/interface_unavailable`；冲突及下游根错误继续使用通用 `data.reason`。下游派发失败时，用户可在提取阶段按同一个配置当前令牌重试，已有采用不回滚。

## 版本与 Worker

匹配仍以 `api_interface_match/1.0` 领取和回传原协议。控制面验证目录版本、绑定、出处与冲突后投影 ID；请求/响应摘要的未知字段和未覆盖动作不参与采用门槛。无画像可用时只查有效关联仓。配置采用后显式续跑使用被冻结的候选/快照引用及 `requiredCurrentSource`。对应提取尝试在 `/v1/requirements/{requirementId}/generation/api/stages/interface_extract/attempts/{attemptId}` 返回 `interfaceConfigRef`。Worker 保持 `api_three_stage/1.0` 普通接口库定义形状，配置引用、标签和排除列表留在控制面。设计、生成、采用、修订和导入按其实际冻结来源解析。

旧 `apiMatchContext` 及旧任务 `interfaceIds` 保留原分支。旧记录和导入结果继续读取。首次统一采用后，旧配置写入口及从零开始的旧匹配入口返回 `interface_config_adopted`。旧确认来源的精确重试保留。

## 启用与迁移

- 新开关 `control_plane.api_interface_match.unified_config_enabled = true` 打开新工作区写入。自动还需要 `enabled = true` 与 AI Worker 配置 `TESTING_AGENT_API_MATCH_CAPABILITIES=1`。旧 `generation_enabled` 仍只用于确认来源。配置变更通过 `config/platform.toml` 和 `python3 scripts/manage.py configure --mode local` 生成，先升级控制面再打开 Worker 能力。关闭统一开关仍可读、可消费已采用状态。
- 使用现有数据库表及 JSON 字段，无需回填或增加 Alembic revision。缺 ADR 0048 表或队列能力列的已初始化同基线库，先使用[接口匹配契约](api-interface-match-contract.md)的 schema 准备流程。通过隔离需求读 `GET /current` 核对能力，再用隔离 Worker 核对领取、回传及普通提取的定义快照。
- 默认 `mtx-match-api-interfaces` Skill 和能力版本沿用现行协议及文件。Skill 能用 `possible`、有效原文证据和正面业务差异同时表达相关性、缺字段；控制面的新归一仅使用这些既有信号。验收时应从 Worker 实际配置的技能存储读取文件路径及 SHA-256，并和仓库 Skill 一致后执行隔离需求。若 Skill 源文件另有更新，按[默认技能发布与回读](skills.md#初始化与覆盖更新)同步到 Worker 所用 Skill store，再回读比对。真实本机组件和真实模型验收使用专用隔离需求。
