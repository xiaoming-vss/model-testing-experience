# 需求 API 接口配置契约

浏览器基址 `/v1/requirements/{requirementId}/generation/api/stages/interface_config`，成功响应使用 `{code,message,data}`。读、编辑、运行、采用分别使用需求项目的 `read/write/execute/review` 权限，继续生成另查本人模型连接与执行权限。接口库项目列表及详情沿用现有授权接口。

## 浏览器接口

| 路由（相对基址） | 请求 | 响应 data |
| --- | --- | --- |
| GET /current | 无 | 当前槽位、可空 `interfaceConfig,legacySeed,legacyMatchRunId,autoCaptureBlockedReason`、`legacySourceState` 和 `capabilities:{unifiedEnabled,matchEnabled,dependencyGraphEnabled}`。尚无槽位时 `currentToken="uninitialized"` |
| GET /legacy-sources | `page` 默认 1，`pageSize` 默认 20，范围 1–100 | `{items,total,page,pageSize}`。每项 `{kind,taskId,confirmationId,runId,seedToken,interfaceCount}`。按时间倒序、同时间按类型和 ID 排列 |
| GET /continuation | 可选 `candidateId,contentToken`，两者同时传入或省略 | `{continuation:null\|{candidateId,snapshotId,contentToken,attemptId,errorCode,errorMessage}}` |
| GET /candidates | `page,pageSize` | 通用分页，摘要追加 `interfaceCount` |
| GET /candidates/{candidateId} | 无 | 通用详情追加 `interfaceConfig,interfaceCount,editable`，有可用采用回执时追加 `adoptedSource`，确认捕获零命中的空版本追加 `emptyFromCapture: true` |
| POST /candidates | `requestId`，可选 `interfaceIds` 或 `legacySource`，可附 `addInterfaceIds,removeInterfaceIds` | 201，`{candidateId,candidateToken,snapshotId,currentAttemptId,replayed}` |
| PATCH /candidates/{candidateId} | `requestId,expectedCandidateToken,expectedAttemptId` 及非空增删差量 | `{candidateId,candidateToken,snapshotId,currentAttemptId,replayed}` |
| POST /candidates/{candidateId}/derive | 同 PATCH，差量可省略 | `{requestId,candidateId,snapshotId,candidateToken}` |
| POST /candidate-run | `requestId,connectionId`，可选 `base` 或 `retryAttemptId` | 202，`{requestId,attemptId,status,replayed}`，状态为 `queued` 或目录查询失败的 `failed` |
| GET /attempts/latest、/attempts/{attemptId} | 无 | `{attempt}`，latest 可为空。包含 `attemptId,status,candidateId,errorCode,errorMessage,warnings` |
| POST /adoption/check、/adoption | 通用 `action:"adopt",requestId,candidateId,expectedCandidateToken,expectedAttemptId,expectedCurrentToken`，可选 `continueAfter,connectionId` | 常规预检/采用回执。采用回执含 `contentToken,continuationAttemptId,continuationError` |

清单结构为 `{schemaVersion:"api_interface_config/1.0",interfaceIds,items}`。每行包括 `interfaceId,source,availability,name,method,path,fullPath,softwareRepositoryId,softwareRepositoryName`，按 ID 去重并同序。来源是 `automatic/manual`。捕获命中的行可附 `matchReason`，为冻结时的简短业务依据。不可用接口保留 ID 并返回空展示字段。库中的手动可选范围为同项目，自动范围仅为该需求有效关联仓。对未经授权的接口 ID 使用相同的不可用响应。

`GET /current` 和 `GET /candidates/{candidateId}` 的自动选中行可附只读 `matchEvidence: {sourceBlockId, locator, quote}`，用于展开同一行的命中原文。`quote` 是该次有效匹配引用的逐字摘引，最多 800 字符。`locator` 从冻结来源块取得，`sourceBlockId` 沿用匹配证据契约，最长 128 字符。显式命中使用已闭合引用的摘引，语义命中使用给出该行理由的评估所引用的摘引。没有符合长度和来源的摘引、手工行或未记录摘引的旧快照省略该字段。客户端可在字段缺省时只显示 `matchReason`。

精确详情的可选布尔字段 `emptyFromCapture` 缺省为 `false`。当前候选的 `interfaceConfig.interfaceIds` 为空，且该版本有成功捕获的无警告发布回执时，控制面依据冻结目录、仓库查询状态和已验证的捕获产物确认零命中。所有冻结仓库查询必须完整（`complete` 或 `empty`），且关联判定没有未解析引用或有效关联。动作须有可核实的非字面摘引。捕获产物只保留动作的来源块，若块内出现字面摘引，无法确认 Worker 已执行比较，字段省略。缺少完整证据或已有 `partial_catalog` 或 `direct_reference_unresolved` 警告时同样省略字段。命中判定先于手工排除及当前目录变更过滤，后续捕获对旧候选的判定没有影响。字段省略或为 `false` 时，客户端使用中性空清单提示。有独立来源证明时才显示手工空清单提示。

保留的自动行随候选编辑、派生和重匹配基准继承已有摘引引用。重新命中时理由和引用一起更新，移除或改为手工行时停止展示该行摘引。采用和历史候选各按自身冻结版本读取，接口定义后续变更不会改写需求摘引。字段沿用需求项目读权限，不接收客户端写入，尝试与写入回执维持原有响应形状。服务端在候选来源快照中记录匹配尝试和摘引 ID，读取时从该需求已冻结的成功匹配结果投影。候选、采用和重匹配基准继续使用原 v1 正文形状。

API 链概览始终包含 `interface_config`，包括尚无任务、统一写关闭、草稿和在途捕获。概览和当前详情使用同一需求的匹配占用和历史来源判定。当前槽位仍表示已采用版本。`active` 反映新捕获或旧匹配在途。旧匹配占用使用 `legacyMatchRunId` 精确读取，统一尝试使用配置尝试 ID。

`unifiedEnabled` 和 `dependencyGraphEnabled` 反映开关和操作者的项目写权限。`matchEnabled` 还需要启用自动匹配及项目执行权限，表示可以提交满足条件的捕获。`legacySourceState` 为 `none/unique/ambiguous`，独立于开关和统一写能力。无已采用清单且只有一个来源时，`legacySeed` 附该来源的 `interfaceConfig`，可供只读预览。多来源时 `legacySeed=null`。使用项目读权限的 `GET /legacy-sources` 查同需求所有有接口的手工任务与已有确认，手工项的 `confirmationId=null`。确认项的 `taskId` 仅作归属和显示，确认身份是 `confirmationId`。

分页项和唯一的 `legacySeed` 都提供可空 `runId`。手工项为 `null`，确认项为持久化确认所关联的旧运行 ID，用于 `GET .../interface-match/runs/{runId}` 精确读取。原范围恢复使用该确认的 `confirmationId` 与其最近的失败提取尝试 ID。`GET .../interface-match/runs/latest` 用于独立发现最新历史。

`legacySource` 必须是 `{kind:"manual_task",taskId,expectedSeedToken}` 或 `{kind:"confirmed_match",confirmationId,expectedSeedToken}`，令牌从对应项的 `seedToken` 取得。创建候选和以历史为捕获基准都在需求写锁内重验范围、来源身份和令牌。不存在或跨需求的来源返回 404，权限不足返回 403，令牌失配返回 409 `concurrent_change`。复制只建立新候选，不改旧任务或确认。也可用 `POST /candidates` 的 `interfaceIds:[]` 显式从空新建，编辑、派生和采用统一候选不受历史歧义阻塞。

捕获 `base` 支持 `{kind:"current",expectedCurrentToken}`、`{kind:"candidate",candidateId,expectedCandidateToken,expectedAttemptId}` 或 `{kind:"legacy",legacySource}`，也可用 `retryAttemptId` 按原捕获基准重试，二者互斥。省略 `base` 时优先使用当前采用。多来源且无已采用时，无基准或空当前槽的请求返回 409 `ambiguous_legacy_source`。应选精确历史种子或先建立、选定统一候选。冻结了明确基准的捕获按该基准和目录核验发布。当前视图的 `autoCaptureBlockedReason` 依次反映 `disabled`、`stage_active`、`ambiguous_legacy_source` 或 `null`。最后一种历史歧义仅限制隐式捕获。读取和捕获完成均不产生采用。

`queued/running/succeeded/empty/failed` 是匹配尝试投影。捕获完成后返回 `succeeded` 和可编辑的 `candidateId`，零命中时保留基准选集，基准为空时发布空候选。历史尝试仍可能返回 `empty` 和空 `candidateId`。当前采用由成员单独确认。未收录的仓库、目录版本漂移和已失效的继承项可见于 `warnings`。冻结候选可派生，新修改保存新的尝试和令牌。移除与清单一起保存。重复追加已手工加入的 ID 保留原候选令牌、快照和尝试身份。相同请求 UUID、请求体和发起人重放原回执。明确失败后用新 UUID 和 `retryAttemptId` 重试。权限回读仍生效。

失败、错误和取消均投影为可重试的 `failed`。尝试读取返回固定的服务端错误码与提示。目录查询失败为 `repo_query_failed`（接口目录查询失败，请重试），其余为 `match_failed`（匹配未完成，请重试）。当概览显示该失败时，`interface_config` 的 `state=failed`，`failureRunId` 等于精确尝试的 `attemptId`，`failedAt` 给出结束时间，`errorCode` 和 `errorMessage` 与该尝试相同。概览和尝试接口均使用公开提示。

配置写入或采用成功提交时记录已观察到的捕获失败身份。后续概览展示该次配置操作，仅在更新的捕获失败后重新显示失败。精确尝试仍可按原 ID 读取和重试。已有记录缺少该顺序标记时沿用时间比较，同一秒内保留捕获失败，下一次配置写入建立明确顺序。原请求重放和无变更编辑沿用原状态。

切换前已入队的隐式捕获沿用旧发布守卫。其绑有历史手工选集的任务按旧规则优先，其余历史记录不会改变该次冻结基准。见 [ADR 0054](adr/0054-retire-api-dual-track.md)。

典型 409 原因包括 `concurrent_change`、`request_reused`、`candidate_frozen`、`stage_active`、`interface_unavailable`、`ambiguous_legacy_source`，以及开关状态 `api_interface_config_disabled/api_interface_match_disabled`。统一路径有在途匹配时 `stage_active` 带 `attemptId`；由旧运行阻塞时带 `legacyMatchRunId`。当前视图只投影仍在途或有可用未确认候选的最新旧运行。在旧版路径按该 ID 精确读取，已确认、失败或无可用候选时不提供恢复 ID。未采用或空配置不能推进。采用预检通过 `blockingSources[].reason` 表达 `empty_interface_selection/interface_unavailable`；冲突及下游根错误继续使用通用 `data.reason`。下游派发失败时，用户可在提取阶段按同一个配置当前令牌重试，已有采用不回滚。

`GET /continuation` 默认恢复当前采用，传精确候选 ID 和采用令牌可读取同需求的历史采用。匹配的提取取该次采用最新的首次执行或重试；已请求续跑但尚未排队会从采用回执恢复 `attemptId:null,errorCode:"continuation_not_queued"`。已排队尝试可按 `attemptId` 查询详情。历史查询不改变当前，重试必须携带被采用版本的 `requiredCurrentSource.expectedCurrentToken`。旧快照没有采用令牌时，只通过原采用回执的确定续跑标识恢复首次提取。统一采用请求用原 UUID 重放时，只回读该次采用下的最新精确尝试和续跑状态。尚未排队时继续通过显式提取重试推进。每次采用的自动续跑在写锁内检查并复用已经排队或完成的同次采用提取。

两个恢复入口均使用 `POST /v1/requirements/{requirementId}/generation/api/stages/interface_extract/candidate-run`。除 `requestId` 和本人 `connectionId` 外，恢复请求提交 `requiredCurrentSource:{chainKind:"api",stage:"interface_config",sourceKind:"current",expectedCurrentToken}` 及 `continuationRetry:{expectedAttemptId}`。从 `GET /continuation` 观察到 `continuation_not_queued` 时显式传 `expectedAttemptId:null`，观察到 `extraction_failed` 或 `extraction_canceled` 时传该尝试 ID。控制面在同一派发写锁内检查采用令牌与最新精确续跑状态。观察过期时返回 HTTP 409，`data:{reason:"continuation_changed",attemptId}` 给出同次采用的最新尝试 ID，尚无尝试时为 `null`。客户端按同一采用身份重新读 `GET /continuation`。采用令牌过期沿用原 `concurrent_change`；无采用时保持原上游守卫。成功响应仍为 `{requestId,attemptId,replayed}`，相同请求重放原已派发尝试。省略 `continuationRetry` 或传 `null` 时沿用普通派发语义，用户仍可在提取成功后主动开始新一轮生成。

## 版本与 Worker

统一配置捕获使用 `api_interface_capture/1.0` 领取，快照指定 `mtx-capture-api-interfaces`。捕获快照和结果均标记 `matchMode: interface_capture`。在途旧场景匹配仍使用 `api_interface_match/1.0` 能力和 `mtx-match-api-interfaces`。控制面验证目录版本、绑定、出处与冲突后发布接口清单。无基准图的捕获候选中 `graph` 和 `validation` 为 `null`。显式引用只纳入可确定唯一身份的接口。全局接口 ID 可以定位目录中已读记录。方法路径须在完整检索范围内唯一，明确指定仓库 ID 时以该仓库为范围。部分仓库未查全时返回 `partial_catalog`。引用无法确定、失效或冲突时同时返回 `direct_reference_unresolved`，用户可手工补选。无显式引用的动作可依据独立业务证据匹配。无画像可用时只查有效关联仓。配置采用后显式续跑使用被冻结的候选/快照引用及 `requiredCurrentSource`。对应提取尝试在 `/v1/requirements/{requirementId}/generation/api/stages/interface_extract/attempts/{attemptId}` 返回 `interfaceConfigRef`。Worker 保持 `api_three_stage/1.0` 普通接口库定义形状，配置引用、标签和排除列表留在控制面。统一来源异步任务在领取、快照、凭据读取和活动事件应用时重验发起人的项目执行权限及个人连接。设计、生成、采用、修订和导入按其实际冻结来源解析。

旧手工写入与旧场景启动、选择、重匹配、新确认已退役。普通 `interface_extract` 派发要求已采用接口配置，缺失时返回 400 `pending_upstream`。历史提取、设计、生成和导入以各自已冻结的根继续读取和校验。对应 Worker 可按原租约回传。专用历史恢复只允许原确认范围与最近失败、取消或错误尝试。详见[历史匹配契约](api-interface-match-contract.md)和 [ADR 0054](adr/0054-retire-api-dual-track.md)。

纯捕获使用评估引用的冻结原文核对语义证据。HTTP 方法和路径、单独或句内的路径以及已知目录 ID 都是字面证据。独立出现或明确标注为接口 ID 的 UUIDv4 也属于字面证据，即使对应记录超出可见目录，支持大小写和紧凑写法。UUID 判定识别 Markdown 行内强调和代码标记，摘引逐字保留。业务句子内的订单等业务 UUID 可随业务原文参与语义匹配。省略结构化引用时，字面证据不能作为语义自动选集依据，控制面对这类评估沿用 `direct_reference_unresolved` 警告。直接捕获仍校验引用、目录身份和查询完整性。

## 接口依赖图与场景集合

当前和候选详情的 `interfaceConfig` 增加可空 `graph`、`validation` 和 `matchReport`。清单行追加 `recordVersion` 和 `definitionDigest`，不可用时为空。当前视图的 `capabilities.dependencyGraphEnabled` 与统一配置有效范围一致。调用方仍按动作检查项目权限。

`matchReport` 是历史图匹配在**当前选集**上的只读重算，仅在候选快照 `source.matchAttemptId` 指向旧版成功匹配输出时返回。当前视图和候选明细都按各自选集给出该字段；创建、编辑、派生回执只返回候选标识与版本（`candidateId`、`candidateToken`、`snapshotId`，创建和编辑另带 `currentAttemptId` 与 `replayed`），不含 `content`、`interfaceConfig` 或 `matchReport`，前端保存后按候选 ID 重新读取明细，因此同一动作在补选或移除后立即反映新的覆盖。每个动作给出 `order`、所属场景、`verb`/`object`、`required`、冻结材料（`sourceBlockId`、`locator`、`quote`）、`coverage`（命中的选集接口、`fit`、版本漂移标记、字段证据与原文摘引）、可补选接口 `candidates` 和未覆盖原因 `reasonCode`/`reasonDetail`。字段证据只收录摘要已证实的字段差异（`judgment` 为 `supports` 或 `matches`），逐项带 `judgment` 供界面区分支持与字段匹配；摘要无法判断的差异不作为证据输出，只通过 `unverifiedFields` 给出条数。覆盖按当前选集重算，因此从配置移除接口后同一动作的 `coverage` 变为空且原因为 `excluded`；重新加入后恢复。未覆盖原因取值为 `unmatched`、`search_incomplete`、`direct_reference_unresolved`、`not_selected`、`version_drift`、`excluded`、`interface_unavailable`、`unbound`，其中后五者由当前选集和接口库绑定派生，与 worker `unresolved` 码相互独立，且判定优先于比较上限/引用失效：`not_selected` 表示命中接口仍在选集外且可直接补选，`version_drift` 表示命中接口定义在匹配后已更新（补选使用当前定义），`excluded` 表示已从选集移除（可读时 `reasonDetail` 指明在图上「＋添加接口」补回，不可读时要求先恢复定义或绑定），`interface_unavailable` 表示当前选集里的命中接口定义不可用，`unbound` 表示命中接口未绑定到当前仓库或已从接口库移除、无法直接补选。`unmatched` 只用于材料没有给出任何接口引用的动作：冻结仓库未完整查询（worker `repository_search_incomplete`）与比较上限同属 `search_incomplete`，并带出该缺口的说明；材料给出引用但控制面无法在原文与接口库中唯一闭合时属于 `direct_reference_unresolved`，不得回落为 `unmatched`。选集状态无法解释未覆盖时，`reasonDetail` 带出冻结匹配首个非 `limit_reached` 缺口说明；另有证据不足候选时再补一句条数，条数只统计响应实际带回的 `status=needs_choice` 候选。`candidates` 逐项给出 `interfaceId`、名称、方法、路径、仓库、`fit`、`status` 与版本信息：`ready` 为证据充分、定义未漂移且不在选集或排除列表中的可补选接口；`drifted` 为命中但定义已更新，附 `matchedRecordVersion` 与当前 `recordVersion`，仍可补选；`needs_choice` 为摘要已评估但未被证据充分规则采纳的候选，`selected` 标记区分已在选集与可补选；`unbound` 为未绑定当前仓库的命中，只展示、不可补选。所有字段差异都为 `conflicts` 的评估说明证据反对该接口，不进入候选。为保证响应稳定，每个动作最多返回 2 条材料、6 条字段证据、3 条摘引和 8 个候选接口，按 `ready`、`drifted`、`unbound`、`needs_choice` 排序：命中触发的状态整体排在只剩评估证据的行之前，同一状态内命中行也排在仅评估行之前，因此返回的原因所点名的命中接口不会被截断；已移除的命中即使定义已不可读也按 `excluded` 解释。

创建、编辑、派生可随清单变更提交完整 `graph`，省略或传 `null` 时保留图，空 `scenarios` 清除图。场景稳定标识为 `scenarioId`，目标为 `targetStepId`。步骤以 `stepId` 引用 `interfaceId`，同一接口可在不同步骤重复使用。新增人工步骤可省略接口版本和摘要，由服务端按需求所属项目确认。移动 `position` 不改变执行内容。删除节点会清理依赖和输入。重新匹配继承所选候选或采用图、人工节点和连线以及已移除步骤/关系标识。旧版图匹配中的接口版本漂移和匹配冲突可形成复核缺口。

```json
{
  "schemaVersion": "api_dependency_graph/1.0",
  "scenarios": [{
    "scenarioId": "task-detail",
    "title": "任务详情",
    "targetStepId": "detail",
    "steps": [
      {"stepId": "create", "interfaceId": "task-create", "source": "manual"},
      {"stepId": "detail", "interfaceId": "task-detail", "source": "manual"}
    ],
    "dependencies": [{
      "dependencyId": "task-id",
      "fromStepId": "create",
      "toStepId": "detail",
      "kind": "data",
      "source": "manual",
      "binding": {"fromPointer": "/metadata/id", "toPointer": "/path/id"}
    }],
    "inputs": []
  }]
}
```

- `kind` 为 `sequence/data/state`。数据边的响应指针始于 JSON 正文根，支持 `/metadata/0/id`。请求目标可指向 `/path/name`、`/query/name`、`/header/name` 或 `/body/…`。状态边用 `condition:{pointer,equals}` 核对前置响应的标量值。缺少映射或可核验状态时保留缺口。
- 匹配由控制面写入 `source:"automatic"` 和 `evidenceRefs`。例如 `material:adopted-snapshot-id:B1` 指向冻结材料块，`interface:task-create:sha256-digest` 指向冻结库定义。原样提交可以保留自动出处。改写自动内容时提交人工来源、空证据列表和可选 `note`。模型给出的字段须通过库定义核验。
- `validation.scenarios[]` 包含 `scenarioId,status,executionOrder,gaps`。合法图中的实例可为 `ready` 或 `incomplete`，后者无可执行顺序。缺口提供 `code,detail,stepId,dependencyId,field`，位置字段可空。悬空、自连、成环、重复和绑定冲突以 `invalid_dependency_graph` 拒绝。有定位信息时通过错误中 `validation` 返回 `invalid`。结构合法的草稿可采用；就绪计划从采用时所校验的定义冻结。
- 明示或待确认业务前置保留 `unverified_business_precondition`，返回 `stepId,constraintId,verificationMode`。缺省模式为 `runtime_state`。运行时前置需由目标步骤的入边用可执行 `condition:{pointer,equals,constraintId}` 核验。外部事实可提交场景的 `businessReviews:[{stepId,constraintId,definitionDigest,note}]`，范围须匹配当前步骤和冻结定义，并经过既有采用审核。人工复核无法解除运行时前置。同场景其他关系和布局编辑保留未解决的缺口。
- 状态断言只解除本场景中目标 `stepId` 与 `constraintId` 均匹配的运行时缺口。匹配结果中只有步骤位置、只有场景范围或未关联前置条件的运行时缺口继续阻塞预览和导入，即使同一步骤已有可执行断言。临时移除场景、基于该候选重匹配并恢复相同场景标识时，已保存的前置条件仍绑定原场景与步骤。
- 同一候选继承链内，按场景、步骤和 `constraintId` 合并同一前置条件。任一记录要求运行时证明或模式缺省时，合并后的 `verificationMode` 为 `runtime_state`。模型重分类、省略条件或在步骤暂时移除时回传均遵守这一规则。同一模型回传重复声明约束 ID 时，匹配失败且不发布候选。
- 带 `basisStatus: inferred` 的运行时前置只有在同作用域已保存前置或缺口，或本轮有对应状态边或已报告状态缺口时，才进入归并。精确关联但缺少可执行条件的状态边也会保留运行时证明要求。移除该边后，仍须用同一作用域的状态断言核验前置。
- 重匹配产生的草稿会保留失效人工复核，并用带 `stepId` 和 `constraintId` 的 `invalid_business_review` 标记为 `incomplete`。在同一次图编辑中可以撤销该复核并提交对应状态断言。直接保存失效复核仍返回 `invalid_dependency_graph`。历史采用的图及计划继续按原令牌读取。
- `inputs[]` 的 `{name,stepId,toPointer}` 声明所选 API 环境变量。显式的 JSON 数组或对象输入以 JSON 文本保存，排队前校验基本类型。数据边仅提取响应标量。请求文件、原始请求体和无法核验的复合结构发出缺口。

| 路由（相对基址） | 权限和请求 | 成功响应 data |
| --- | --- | --- |
| POST /scenario-collection/preview | 项目 `read`，`candidateId,contentToken,scenarioId` 和可选 `requireCurrent` | 请求原身份、`title,inputs,items`。逐步提供 `stepId,interfaceId,step,name,request,bindings,extractRules,assertRules` |
| POST /scenario-collection/import | 项目 `write`，同预览请求字段，加 `requestId,name` | `collectionId,importedCaseCount,replayed` |

使用采用回执的 `contentToken`，可精确指向同需求中的历史采用。未就绪场景返回 `scenario_incomplete`，其他场景与普通三阶段生成仍可继续。导入创建独立集合，使用同一事务冻结顺序与规则、创建用例并记录请求 UUID。运行沿用 `POST /v1/api-collections/{collectionId}/run` 和 `environmentId`。缺少输入返回 `scenario_inputs_missing_or_invalid`，提示对应步骤、字段和变量名。场景集合按原计划整体运行。单步调试和普通 YAML 导入需使用普通集合。

从当前采用打开的预览和导入传 `requireCurrent: true`。服务端锁定当前槽，同时核对 `candidateId` 和采用回执的 `contentToken`。身份不一致返回 HTTP `409`，`data.reason` 为 `concurrent_change`。新导入在生成、写入集合和记录回执的同一个事务内核对当前槽。已提交的相同请求在检查当前槽前返回原回执，即使当前采用后来变化。省略或传 `false` 都按明确指定的历史采用身份访问，并使用相同的请求签名。

MySQL 报告确认可回滚的死锁 `1213` 时，场景导入会在整个事务回滚后最多再尝试两次。每次都重新鉴权、以锁定读检查原请求回执，并按原请求核对采用身份。

在有读取权限的候选详情中，`adoptedSource:{"candidateId":"frozen-candidate-a","contentToken":"adoption-token-a"}` 直接用作历史场景预览或导入的来源。按同一冻结尝试的有效采用回执 `createdAt` 降序选择，同一时间以回执 ID 降序确定。草稿、从未采用及仅有旧无令牌回执的候选省略此字段。候选编辑继续使用独立的 `candidateToken`。

失败短路和 DFMR 定义形状的隔离运行见[验收记录](records/dfmr-api-dependency-isolated-acceptance.md)。

## 启用与迁移

- 部署样例启用 `control_plane.api_interface_match.unified_config_enabled`，手工建清单无需自动匹配。自动还需要 `enabled=true` 与 AI Worker 的 `TESTING_AGENT_API_MATCH_CAPABILITIES=1`。`generation_enabled` 仅用于已有确认来源及有限恢复。通过 `config/platform.toml` 和 `python3 scripts/manage.py configure --mode local` 生成配置。切换控制面和 Studio 前核对当前部署配置，已有显式值需要运维确认。统一开关关闭时配置工作区只读。保留请求重放、已有采用的继续派发和历史读取。
- 图保存在现有候选 JSON。集合使用单基线新增的可空列 `api_collections.scenario_plan_json`。早于本变更的已初始化同基线库按[场景集合 schema 准备](api-scenario-collection-schema.md)补列。缺 ADR 0048 表或队列能力列时还需执行[接口匹配契约](api-interface-match-contract.md)的 schema 准备流程。通过隔离需求读 `GET /current` 核对能力，再用隔离 Worker 核对领取、回传及普通提取的定义快照。
- 默认 `mtx-match-api-interfaces` Skill 和能力版本沿用现行协议及文件。Skill 能用 `possible`、有效原文证据和正面业务差异同时表达相关性、缺字段；控制面的新归一仅使用这些既有信号。验收时应从 Worker 实际配置的技能存储读取文件路径及 SHA-256，并和仓库 Skill 一致后执行隔离需求。若 Skill 源文件另有更新，按[默认技能发布与回读](skills.md#初始化与覆盖更新)同步到 Worker 所用 Skill store，再回读比对。真实本机组件和真实模型验收使用专用隔离需求。

统一工作区读取：overview 仅在 interface_config 阶段有可解析的当前采用选集时返回可选 interfaceCount（去重接口数），其余情况省略。GET interface_config/current 返回只读 profileContext：hasAdoptedProfile、可选 profileCandidateId、invalidated 和 backendRepositories；列表仅含当前需求在同项目绑定的 backend/fullstack 软件仓库的 softwareRepositoryId、name、role，不返回连接、克隆地址或凭据。缺失或损坏的角色内容按未采用返回，失效槽返回 invalidated=true；此提示无需文件存储，不改变两个任务的独立性。
