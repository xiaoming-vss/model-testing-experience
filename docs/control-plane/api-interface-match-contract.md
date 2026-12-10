# MTX API 接口匹配 v1 契约

本文定义旧场景匹配与确认。统一接口配置的捕获能力、Skill 和普通 API 下游见[统一接口配置契约](api-interface-config-contract.md)。

浏览器基址 `/v1/requirements/{requirementId}/generation/api/interface-match`。成功使用现有 `code/message/data` 信封，冲突 HTTP 409 的 `data.reason` 是机器可读原因。写入请求的 `requestId` 为 UUID，重放须使用原身份及请求体。

| 操作 | 请求 | 响应 data |
| --- | --- | --- |
| POST /runs | requestId, connectionId | runId, attemptId, status, replayed |
| GET /runs/latest 或 /runs/{runId} | | run，可为空；包含状态、来源、候选、草稿、确认 |
| PATCH /runs/{runId}/selection | requestId, expectedDraftRevision, changes, repositoryReviews | draftRevision, selections, eligibleScenarioIds |
| POST /runs/{runId}/confirm | requestId, connectionId, candidateId, expectedDraftRevision, scenarioIds, acknowledgeExcludedScenarioIds | confirmationId, matchCurrentToken, extractionAttemptId, status, replayed |
| POST /runs/{runId}/retry | requestId, connectionId, reason | 新 runId, previousRunId, attemptId, status, replayed |
| POST /confirmations/{confirmationId}/retry-extraction | requestId, connectionId, failedAttemptId | confirmationId, extractionAttemptId, status, replayed |

首次 `POST /runs` 在锁内发现已有可编辑的最新运行时返回 HTTP 409，`data` 为 `{"reason":"editable_run_exists","runId":"match-run-id"}`。浏览器按该 `runId` 回读草稿。相同请求仍按原回执重放，显式刷新使用 `refresh_sources`。

旧场景匹配快照指定 `mtx-match-api-interfaces`，结果沿用 v1 场景结构。过渡版本已写入旧入口的捕获候选仍可读取，此时 `freshness=needs_review`、`eligibleScenarioIds=[]`，编辑或确认返回 `draft_unavailable`，可通过 `refresh_sources` 重新匹配。已确认记录继续按原身份读回。

确认与提取重试回执包含 `requirementId`、`requestId`、`runId`、`candidateId`、`confirmationId`、`extractionAttemptId`、`status` 和 `replayed`。其中 `runId` 和 `candidateId` 属于被确认的匹配运行和匹配候选。相同请求重放保持身份一致。历史回执可缺少无法从现存确认记录核对的身份字段。

Worker 领取请求可传 `capabilities: string[]`。匹配需 `api_interface_match/1.0`，匹配来源的 API 提取、设计及生成需 `api_match_context/1.0`。未声明能力的 Worker 继续领取原任务。匹配领取的 `taskType` 为 `api_interface_match`，`currentStage` 为 `match`。GET snapshot 的 `run.apiMatchInput` 版本为 `api_interface_match_input/1.0`；最终完成事件用 `configJson.apiInterfaceMatch` 返回 `api_interface_match_result/1.0`。控制面补充 `matchStatus` 与 `preselectedRef`，Worker 不提交这两个派生字段。相关动作、场景或顶层缺口的冲突证据，以及 `needs_confirmation` 前置约束，都需要人工决定。跨请求数据、状态和顺序缺口保留，仍可预选其他条件符合的直接引用。

匹配确认来源的三阶段任务沿用 `api_case_generate` 类型，`run.apiMatchContext.schemaVersion` 为 `api_match_context/1.0`。各接口的 `interfaceKey` 由控制面分配，`run.interfaces[]` 和提取产物使用同一组键。上下文包括 confirmationId、scopeDigest、interfaces（以键索引，含接口 ID、版本、动作 ID）、scenarioIds、excludedScenarioIds、scenarios、evidence 和 coverageGaps。手动任务缺省此字段。

## 浏览器状态与选择

- `run.status` 为 `queued`、`running`、`awaiting_confirmation`、`confirmed` 或 `failed`。已无可用绑定时返回 `empty_repository_scope`。所有有效仓查询失败仍保存终态 run，`failureReason=repo_query_failed`。完整空目录允许模型提取场景并返回无候选。
- `run.freshness` 为 `current`、`needs_review` 或 `superseded`。候选包含 `candidateId`、`candidateVersion`、`scenarios`、`actionMatches`、`catalog`、`evidence`、`coverageGaps`。浏览器仍需处理来源失效、版本变化和重复写入返回的 409。正式确认后通过 `confirmation.extractionAttemptId` 衔接现有候选流程。
- `changes[]` 使用 `{actionId, selection}`。选择对象为 `{interfaceId,recordVersion,definitionDigest,origin}`，也可显式传 `null` 取消。来源为 `preselected`、`candidate` 或 `manual_supplement`。现有接口详情增加 `definitionDigest` 和 `fullPath`，手动补选用详情的 `version` 填 `recordVersion`。
- 部分查询时 `run.coverageToken` 标识该候选的覆盖情况。`repositoryReviews[]` 使用 `{scenarioId,coverageToken,acknowledged}`。需要覆盖复核的场景先补齐必需动作并保存复核，再在确认请求传入 `scenarioIds`。用 `acknowledgeExcludedScenarioIds` 明确其余场景。当前版本对部分覆盖统一要求逐选入场景复核。
- 刷新保留证据、动作、约束及依赖能唯一对齐的人工选择或取消状态。匹配新候选时重新派生 `candidate` 或 `manual_supplement`，回传未对齐的原动作和失效原因。可确认场景采用依赖闭包，确认请求的场景子集也必须闭合。浏览器按 `invalidations[]` 提示过期选择，切换接口版本后提交新草稿。重新匹配使用 `reason=match_failed` 或 `refresh_sources`。提取重试针对同一确认来源的最近失败尝试。
- 预览和草稿保存按接口 ID 或方法和路径查找实时目录中的直接引用。预选引用失去唯一性或已失效时，`invalidations[]` 增加 `{actionId, reason: "direct_reference_changed"}`，`eligibleScenarioIds` 排除受影响的场景及依赖它的场景。冻结候选和草稿选择保留供用户复核。确认仍在事务内重验。若目录在预览后变化，确认可以返回 HTTP 409 `direct_reference_changed`，浏览器据此重新读取并提示用户复核。

[浏览器请求与匹配结果模型](../../apps/control-plane/src/testing_agent/schemas/api_interface_match.py)

## 匹配 Worker 负载

`apiMatchInput` 包含 `schemaVersion,skillName,policyVersion,materialRef,profileRef,documentAttachmentIds,materialBlocks,materialItems,repositories,catalog,catalogDigest,scopeAnalysisOmittedReason`。材料条目关联 `sourceBlockIds` 并有 `basisStatus`。仓状态为 `complete,empty,failed,binding_stale,limited`。目录身份为 `interfaceId,recordVersion`，摘要还包括仓 ID、方法、相对及完整路径、定义摘要、可生成标志、标题、说明、标签及请求响应字段摘要。目录摘要省略样例、认证配置及默认值。画像绑定的远端身份由服务器核验，公共投影只含平台仓库标识、覆盖状态、绑定摘要及可安全关联的职责。

匹配 Worker 发送 `completed`，事件带 `attemptId` 和 `configJson.apiInterfaceMatch`。正文有 `schemaVersion,skillRevision,evidence,scenarios,actionMatches,coverageGaps`。候选只引用目录的 `{interfaceId,recordVersion}`，不回传目录副本。引用摘引必须来自冻结材料块。控制面拒绝未闭合的场景和证据引用、未知目录记录、错误版本及依赖环，负责派生 `clear/needs_choice/unmatched/search_incomplete` 与预选。现阶段技能发布由 Worker 集成负责，`skillRevision` 记录 Worker 实际使用的技能版本。

启用 `scenarioGraph` 时，前置条件可声明 `verificationMode:runtime_state|external_fact`，省略时投影为运行时条件。状态关系可选 `constraintId`，必须属于后续动作的前置条件。控制面在图编译时根据已验证的断言或外部事实复核派生缺口。

动作级 `limit_reached` 作为比较不完整的证据保留。有候选时发布 `needs_choice`，空评估发布 `search_incomplete`，两种情况均禁预选。覆盖完整且未截断的空评估为 `unmatched`。提供的 `fieldPath` 必须是对该候选送入比较的冻结摘要可解析的 JSON Pointer，例如 `/responseSummary/status`。纯文字说明可以省略 `fieldPath`。

缺口按其所在容器校验后才参与状态、预选和确认冻结。`actionMatches[].unresolved` 必须属于该动作及其场景，证据来自该动作的材料。`scenarios[].unresolved` 必须属于所在场景，顶层 `coverageGaps` 按每条的 `scenarioId` 定位，两者的证据来自对应场景的材料。显式 `actionId` 必须属于该场景，动作容器内若省略则按所在动作核对归属。提供的 `constraintId` 必须属于该动作，场景或顶层缺口未指定动作时可引用该场景中任一动作的约束。`evidenceIds` 可省略，缺省为空。归属无效的回传使匹配运行失败，无候选可确认。

## API 下游回传

- 提取使用现有 `waiting_review` 进展事件和 `configJson.apiExtraction`。键为 `if_` 加接口平台 ID 的 UTF-8 十六进制表示。控制面检查键集合、方法、完整路径，以及对应定义的必要请求和响应字段。
- 设计沿用 `configJson.apiDesign`，同时在同一进展事件提交 `resultSummaryJson.apiMatchDesignCoverage`。其 `schemaVersion` 为 `api_match_design_coverage/1.0`，`cases[]` 包含 `designCaseId,actionIds,constraintIds`。控制面检查接口、动作、约束和设计用例引用，按同一接口上的每个有效动作和约束派生 `coverageGaps`。业务断言中的 `body_jsonpath` 必须引用冻结提取响应中的字段。生成快照把已校验的覆盖记录置于 `configJson.apiMatchDesignCoverage`。
- v1 回传的 `constraintIds` 使用空数组。控制面核对声明的 ID 归属，对缺少请求值、补丁、断言或获准夹具的可验证链接的约束保留 `constraint_not_covered`。已有冻结设计携带这类约束声明时，应重新生成和采用设计。
- 最终 YAML 沿用单请求 `cases[]`。同一完成事件的 `resultSummaryJson.apiMatchCaseSources` 使用 `schemaVersion=api_match_case_sources/1.0`，按生成顺序回传 `{caseOrderNo,designCaseId,interfaceKey,interfaceId,recordVersion,actionIds,constraintIds}`。同时回传原冻结 `apiExtraction` 和 `apiDesign`。控制面比对已冻结提取、设计、覆盖记录和实际 YAML，核对请求字段、补丁效果、状态码区间和业务断言，并绑定产物摘要。采用和导入重新应用同一校验。候选详情和导入预览提供旁路来源，导入回执按实际写入的 `caseId` 保存关联。
- 提取以实际对象和数组表示冻结定义的容器，递归核对 `properties`、`required`、`additionalProperties` 和 `items`，标量字段可用说明描述。设计回传及采用、生成和导入按列出顺序应用补丁，按最终结构核对冻结定义。设计期望为 `4xx` 时，明确删除的必填字段和精确声明的非法容器替换可用于负向用例。raw 正文以冻结定义中的 `bodyText` 原样提取和生成。
- 控制面派生的 `coverageGaps[]` 包含 `{code,interfaceKey,actionId}`，`constraint_not_covered` 另含 `constraintId`。其余类型为 `action_not_covered`。设计候选的 `apiMatchDesignCoverage`、生成候选和导入预览的 `apiMatchCaseSources` 均包含这组缺口。导入回执证据将其保存为 `apiMatchCoverageGaps`。确认阶段的跨请求缺口仍从 `apiMatchContext.coverageGaps` 读取。
- 确认来源的提取、设计及生成沿用普通的采用与 AI 修订流程。自动分支的自由内容编辑要求使用受检的 AI 修订；手动分支沿用现有编辑。确认中的跨请求状态、顺序和传值只记录为缺口。

## 提取尝试和导入回执读取

以下路径以 `/v1/requirements/{requirementId}/generation/api/stages` 为前缀，沿用需求读权限与任务归属校验。

| 操作 | 响应 `data` |
| --- | --- |
| GET /interface_extract/attempts/{attemptId} | `attemptId,status,candidateId,confirmationId,errorMessage`。按需求、链和提取阶段定位。 |
| GET /generate/imports/{importId} | `importId,targetType,targetId,changedCaseIds,targetCaseCount`，匹配产物可附 `sourceCandidateId,apiMatchCaseSources,apiMatchCoverageGaps`。同时核对源任务和当前导入目标的需求及项目归属。 |

尝试状态为 `pending`、`claimed`、`running`、`success`、`failed`、`canceled` 或 `error`。`success` 表示提取尝试已完成，候选可单独采用。`candidateId` 已无对应候选时为 `null`，手动来源的 `confirmationId` 为 `null`。失败、错误和取消返回固定的脱敏 `errorMessage`，其他状态返回空字符串。`run.confirmation.latestExtractionAttempt` 使用同一投影，仅查该确认来源下最后一次尝试，找不到时为 `null`。

```json
{"attemptId":"extract-attempt-1","status":"pending","candidateId":null,"confirmationId":"confirmation-1","errorMessage":""}
```

正式导入的 `importRecords[]` 使用同一回执投影，`apiMatchCaseSources` 以实际写入的 `caseId` 为键。同操作者用原 UUID 和请求体重放时，在既有导入权限下返回原回执。旧手动或没有匹配映射的历史回执保留基本字段。导入目标已删除或脱离当前需求时，按原身份查询返回 404。

```json
{
  "importId":"import-1","targetType":"api_collection","targetId":"collection-1",
  "changedCaseIds":["case-1"],"targetCaseCount":1,"sourceCandidateId":"candidate-1",
  "apiMatchCaseSources":{"case-1":{"caseOrderNo":1,"designCaseId":"design-1","interfaceKey":"if_1","interfaceId":"interface-1","recordVersion":1,"actionIds":["create"],"constraintIds":[]}},
  "apiMatchCoverageGaps":[{"code":"constraint_not_covered","interfaceKey":"if_1","actionId":"create","constraintId":"requires-ready"}]
}
```

## 本轮实现边界

- 预发布基线仍为 `20261103_0001`，已有同版本数据库时执行下方附加式准备。
- 目录读使用每仓 100 行的有界游标、每仓 1000 条和累计 1.5 MB 摘要上限；材料入口上限为 1 MB。每仓读用独立保存点，在同一个授权和锁定事务中收敛；超限或普通查询失败会阻止预选。死锁、锁超时和连接失效使整次事务失败。保留有效的用户选择，刷新仍重新读取实时目录。
- 仓关联和换绑先查询 GitLab，再进入项目写事务。锁内用仅存在于进程内的连接指纹核对同秒凭据和安全选项更改。发现仓库、关联版本或 GitLab 连接与验证时不一致，写入返回 HTTP 409 `code=3820`，可刷新后重试。权限或连接失效继续返回对应授权错误。
- 可选范围分析暂缺省并记录原因；浏览器轮询返回有界结果快照，无场景分页。正式联调前仍需测量大目录锁等待及返回体积。
- 单请求业务规则的语义一致性和真实技能文件版本由 AI Worker 集成验证。控制面测试通过模拟 Worker 回传验证版本、引用、租约、覆盖旁路及落库。

## 部署、启用与回滚

平台配置使用 `[control_plane.api_interface_match]`，运行文件为 `[api_interface_match]`。两个开关均默认为 `false`。部署控制面和数据库结构后，验收 Worker 领取能力及技能再切换相应开关。

| 开关 | 启用条件与行为 |
| --- | --- |
| `enabled` | 具备 `api_interface_match/1.0` 的 Worker 与匹配 Skill 已验收。开放新匹配、匹配重试和草稿写入。 |
| `generation_enabled` | `enabled=true`，且具备 `api_match_context/1.0` 的 Worker 已通过提取、设计和生成回传验收。开放确认、提取重试、自动下游和自动修订派发。 |

服务端门控返回 HTTP 409，带 `reason=api_interface_match_disabled` 和对应 `capability`。旧 Worker 继续领取手动任务。停止功能时先关闭两个开关并重新加载全部控制面实例。租约扫描会将对应的待领取任务置失败并释放阶段槽，已经领取的任务可完成或按原租约失效。启用状态下未领取超过五分钟的任务同样释放，待对应 Worker 恢复后可按原流程重试。回退至不认识能力字段的控制面之前，先确认新能力任务均结束或已失效，保留已写入的审计数据。

### 已记录相同基线号的 MySQL

在控制面新版本启动前，从新检出目录使用明确指定的目标控制面 TOML 运行检查。旧应用可在准备期间继续使用原表。MySQL DDL 会取得元数据锁，应用步骤安排在合适的维护窗口；执行账号需在目标库具备相关加列、建表和建索引权限。

```sh
uv run --locked --no-dev python scripts/prepare_api_interface_match_schema.py --config "$CONTROL_PLANE_CONFIG"
uv run --locked --no-dev python scripts/prepare_api_interface_match_schema.py --config "$CONTROL_PLANE_CONFIG" --apply
uv run --locked --no-dev python scripts/prepare_api_interface_match_schema.py --config "$CONTROL_PLANE_CONFIG"
```

首次检查缺对象时退出 1，成功检查退出 0。脚本在 MySQL 命名锁下从当前单基线复用静态定义，仅添加缺失的空表、索引和可空能力列，已有队列行保持原值和空能力。它检查已有列和匹配表结构，支持中断后重跑，保持基线号和已有记录。异常结构需按检查结果处理；脚本作用范围为此功能的四项结构，其他历史 schema 差异沿用既有运维流程。空库沿用 `alembic upgrade head`。

## 兼容核对与验收入口

- Studio 的现有接口选择、配置、阶段候选和导入入口保留原协议。接口详情、候选详情与导入预览按需增加可选字段，手动结果的响应省略匹配字段。自动匹配按钮、草稿状态和覆盖展示由 Studio 集成交付。
- AI Worker、历史快照及导入文件继续使用原有任务类型、阶段状态和用例 YAML。新控制面先就绪，再启用 Worker 的能力声明。旧控制面使用严格的领取请求模型，会拒绝新增的 `capabilities` 字段。
- 模拟 Worker HTTP 回传覆盖从匹配到设计、生成和正式导入，并验证同一个 API 链上后续手工配置仍可独立提取。MySQL 专项使用空的临时 `*_test` 库，验证新基线、schema 注释和并发确认。未使用真实 LLM、GitLab、S3 或浏览器。

在 `apps/control-plane` 下复验，`APP_CONF` 指向隔离测试配置。MySQL 环境变量只可指向空的可丢弃测试数据库。

两端可读取同一组合成[冻结请求夹具](../../apps/control-plane/tests/fixtures/api-match-frozen-requests.json)。控制面运行 `tests/test_api_interface_match_alignment.py`。Worker 以 `schema` 作为冻结 `bodySchema`，用每条用例的 `extraction` 或顶层默认值运行 `validate_matched_extraction`，再用 `patch`、`statusClass` 和 `body` 运行匹配请求校验。用 `acceptExtraction`、`acceptDesign` 与 `acceptRequest` 对照三阶段预期。

必填规则以冻结接口定义为准，提取描述中的“必传”保留为文本。[必填对照夹具](../../apps/control-plane/tests/fixtures/api-match-required-fields.json)与 Worker 的 `match_required_fields.json` 字节一致，测试标注“必传”的可选 `expand` 可在 2xx 请求中删除，真正必填的 `customerId` 仍受到保护。

匹配来源按大小写不敏感的 HTTP 头名称验证必填和唯一性。提取或最终请求中同一逻辑头只能出现一次，4xx 缺失设计删除该逻辑头后，其他大小写拼写同样会被拒绝。

```sh
uv run --locked --extra dev python scripts/check.py --fast
uv run --locked --extra dev pytest -q tests/test_api_interface_match_alignment.py \
  tests/test_generation_candidate_workflow_e2e_api.py tests/test_mysql_initialization.py \
  -k 'match or confirm_detects' --tb=short
uv run --locked --extra dev pytest -q tests/test_generation_*_mysql.py \
  tests/test_worker_expiry_mysql.py tests/test_mysql_initialization.py tests/test_schema_comments.py \
  tests/test_generation_candidate_workflow_e2e_api.py tests/test_api_interface_match_alignment.py \
  tests/test_api_interfaces.py tests/test_requirement_software_repository_api.py \
  tests/test_worker_contract.py --tb=short
```
