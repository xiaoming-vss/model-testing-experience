# API 旧场景匹配与历史确认契约

[ADR 0054](adr/0054-retire-api-dual-track.md) 退役旧场景写入口。新配置、捕获与重匹配统一使用[接口配置契约](api-interface-config-contract.md)。

浏览器基址 `/v1/requirements/{requirementId}/generation/api/interface-match`。成功使用 `{code,message,data}` 信封，业务冲突使用 HTTP 409 和 `data.reason`。

| 操作 | 请求 | 响应 data |
| --- | --- | --- |
| GET /runs/latest | 项目读权限 | `{run}`，未有旧运行时为 `null` |
| GET /runs/{runId} | 项目读权限，同需求精确运行 ID | `{run}`，找不到返回 404 |
| POST /confirmations/{confirmationId}/retry-extraction | 项目执行权限，`{requestId,connectionId,failedAttemptId}` | 202，`{confirmationId,extractionAttemptId,status,replayed,requirementId,requestId,runId,candidateId}` |

在原确认属于当前需求、原冻结范围仍有效、最近同确认提取尝试的 ID 和失败、取消或错误状态匹配时，使用当前操作者的本人模型连接重试。旧失败身份已被后续尝试替代返回 409 `extraction_superseded`。状态或范围不符返回 `extraction_not_failed`。原来源已漂移返回 `source_stale`。原请求 UUID、操作者和请求体重放原回执。回执里的 `runId` 与 `candidateId` 属于被确认的旧匹配，不是提取候选。历史回执可缺少无法从现存确认记录补齐的字段。

旧场景启动、草稿选择、场景重匹配与新确认的路由已删除。需要重用历史接口时，从统一配置读取显式种子。旧运行继续显示原投影，现有 `selections`、`draftRevision`、`repositoryReviews`、`eligibleScenarioIds` 用于回放。过渡版写入旧路径的捕获产物仍可读取，其 `freshness=needs_review`、`eligibleScenarioIds=[]`。

Worker 领取请求可传 `capabilities: string[]`。匹配需 `api_interface_match/1.0`，匹配来源的 API 提取、设计及生成需 `api_match_context/1.0`。未声明能力的 Worker 继续领取原任务。匹配领取的 `taskType` 为 `api_interface_match`，`currentStage` 为 `match`。GET snapshot 的 `run.apiMatchInput` 版本为 `api_interface_match_input/1.0`；最终完成事件用 `configJson.apiInterfaceMatch` 返回 `api_interface_match_result/1.0`。控制面补充 `matchStatus` 与 `preselectedRef`，Worker 不提交这两个派生字段。相关动作、场景或顶层缺口的冲突证据，以及 `needs_confirmation` 前置约束，都需要人工决定。跨请求数据、状态和顺序缺口保留，仍可预选其他条件符合的直接引用。

匹配确认来源的三阶段任务沿用 `api_case_generate` 类型，`run.apiMatchContext.schemaVersion` 为 `api_match_context/1.0`。各接口的 `interfaceKey` 由控制面分配，`run.interfaces[]` 和提取产物使用同一组键。上下文包括 confirmationId、scopeDigest、interfaces（以键索引，含接口 ID、版本、动作 ID）、scenarioIds、excludedScenarioIds、scenarios、evidence 和 coverageGaps。手动任务缺省此字段。

## 历史运行投影

- `run.status` 为 `queued/running/awaiting_confirmation/confirmed/failed`，沿用已保存的尝试和候选状态。早期数据可有 `failureReason=repo_query_failed`。
- `run.freshness` 为 `current/needs_review/superseded`。旧候选保留 `candidateId,candidateVersion,scenarios,actionMatches,catalog,evidence,coverageGaps`。接口定义与证据漂移通过 `invalidations[]` 表达。预选直接引用失效时，可见 `direct_reference_changed`。
- `selections` 以动作 ID 记录 `{interfaceId,recordVersion,definitionDigest,origin}` 或 `null`。原来源为 `preselected/candidate/manual_supplement`。已有确认通过原 `confirmation.extractionAttemptId` 或 `confirmation.latestExtractionAttempt` 读取提取。

[浏览器与 Worker 模型](../../apps/control-plane/src/testing_agent/schemas/api_interface_match.py)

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

## 部署边界

此切换复用已安装 [ADR 0048](adr/0048-api-interface-match-confirmation.md) 和 [ADR 0049](adr/0049-unified-api-interface-configuration.md) 结构的数据库，无需迁移。空库由唯一预发布基线初始化。历史安装及结构验证工具见相应 ADR 和[部署指南](../deployment.md)。

更早的同基线号数据库可用[历史匹配结构检查脚本](../../apps/control-plane/scripts/prepare_api_interface_match_schema.py)核对既有表和能力列。仅在旧环境缺少 ADR 0048 的结构时，才按目标库维护流程使用该脚本的 `--apply`。本次应用切换沿用已经具备对应结构的库。

平台配置使用 `[control_plane.api_interface_match]`。样例默认启用统一手工配置。自动捕获与历史确认派发默认关闭。

| 开关 | 启用条件与行为 |
| --- | --- |
| `enabled` | 对应 Worker 与技能已验收。允许新统一捕获和在途旧场景匹配的后续领取。 |
| `generation_enabled` | `enabled=true` 且 `api_match_context/1.0` 已验收。允许已有确认范围的提取精确重试及历史下游派发。 |

派发门控返回 HTTP 409 和 `reason=api_interface_match_disabled` 及 `capability`。开关关闭后，未领取的受限任务由现有扫描路径终止，已领取任务沿原租约完成或失效。由对应 Worker 读取或回传历史快照须保留原协议与 Skill。跨版本回退前停止相关新派发并等待在途任务，保留候选和回执。

## 兼容核对与验收入口

- Studio 同版本切换到统一配置。历史面板保留精确运行、提取和导入回执，只提供明确历史种子复制及同范围精确重试。
- AI Worker 的领取、冻结字段、完成事件和用例 YAML 沿用原协议。API/UI Worker 执行正式资产的协议独立。
- SQLite HTTP 回归和隔离 MySQL 通过已有匹配及确认夹具验证回传、提取恢复、冻结设计/生成、导入和原身份回执。

在 `apps/control-plane` 下复验，`APP_CONF` 指向隔离测试配置。MySQL 环境变量只可指向空的可丢弃测试数据库。

两端可读取同一组合成[冻结请求夹具](../../apps/control-plane/tests/fixtures/api-match-frozen-requests.json)。控制面运行 `tests/test_api_interface_match_alignment.py`。Worker 以 `schema` 作为冻结 `bodySchema`，用每条用例的 `extraction` 或顶层默认值运行 `validate_matched_extraction`，再用 `patch`、`statusClass` 和 `body` 运行匹配请求校验。用 `acceptExtraction`、`acceptDesign` 与 `acceptRequest` 对照三阶段预期。

必填规则以冻结接口定义为准，提取描述中的“必传”保留为文本。[必填对照夹具](../../apps/control-plane/tests/fixtures/api-match-required-fields.json)与 Worker 的 `match_required_fields.json` 字节一致，测试标注“必传”的可选 `expand` 可在 2xx 请求中删除，真正必填的 `customerId` 仍受到保护。

匹配来源按大小写不敏感的 HTTP 头名称验证必填和唯一性。提取或最终请求中同一逻辑头只能出现一次，4xx 缺失设计删除该逻辑头后，其他大小写拼写同样会被拒绝。

```sh
uv run --locked --extra dev python scripts/check.py --fast
uv run --locked --extra dev pytest -q tests/test_api_interface_match_alignment.py \
  tests/test_generation_candidate_workflow_e2e_api.py tests/test_mysql_initialization.py \
  -k 'match or historical_confirmation or legacy_seed' --tb=short
uv run --locked --extra dev pytest -q tests/test_generation_*_mysql.py \
  tests/test_worker_expiry_mysql.py tests/test_mysql_initialization.py tests/test_schema_comments.py \
  tests/test_generation_candidate_workflow_e2e_api.py tests/test_api_interface_match_alignment.py \
  tests/test_api_interfaces.py tests/test_requirement_software_repository_api.py \
  tests/test_worker_contract.py --tb=short
```
