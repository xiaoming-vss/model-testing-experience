# API 接口捕获与历史确认来源

[ADR 0052](../control-plane/adr/0052-api-interface-capture.md) 定义自动接口配置的接口捕获。旧确认及其三阶段来源见 [ADR 0048](../control-plane/adr/0048-api-interface-match-confirmation.md) 和[历史匹配契约](../control-plane/api-interface-match-contract.md)。

- `api_interface_match/match` 读取 `run.apiMatchInput`。捕获快照携带 `matchMode: interface_capture` 和 `skillName: mtx-capture-api-interfaces`，领取能力为 `api_interface_capture/1.0`。旧快照用 `mtx-match-api-interfaces` 和旧场景结果，仍按原冻结用途、领取身份和租约回传。
- 材料轮从冻结原文提取最多 100 个待匹配要点及逐字摘引。来源可核对且唯一的明确引用直接捕获。对方法路径要求相应仓库范围完整，带仓库 ID 的引用以该仓为范围。全局接口 ID 可定位已读记录。无明确引用时按业务词项召回，每要点比较最多 20 条精简接口摘要，每批最多 8 个要点。目录为空时直接回传空捕获。
- 独立会话禁用工具。Worker 检查材料摘引和归属、直接引用、候选 ID 和版本。各轮最多修复一次，修复提示最多列 20 项定位。空匹配是正常结果。显式重试用新请求 UUID 和失败的 `retryAttemptId` 复用基准配置，由控制面重新冻结输入。终态回传继续使用 outbox。
- 材料输出中的 `points[].references` 必填。纯业务描述使用空数组。HTTP 方法和路径、单独或句内的路径、已知目录 ID、独立出现或明确标注为接口 ID 的 UUIDv4 都属于字面证据。UUID 判定识别 Markdown 行内强调和代码标记，摘引逐字保留。业务句子内的订单等业务 UUID 可随业务摘引进入语义比较。要点含字面证据且引用为空时跳过语义比较，其他要点仍按各自摘引处理。直接捕获仍要求可核对的结构化引用和合格的目录记录。
- 回传 `configJson.apiInterfaceMatch` 沿用 `api_interface_match_result/1.0`，增加 `matchMode: interface_capture`，`dependencies`、`unresolved`、`coverageGaps` 均为空。相关性依据放在 `differences[].note`，`skillRevision` 是通过清单校验的 `SKILL.md` 的 SHA-256。

## 历史确认来源

- v1 快照继续使用 `mtx-match-api-interfaces`，沿用场景、动作、依赖与证据契约。带 `scenarioGraph` 的旧在途快照仍执行原有依赖轮。旧场景结果沿用缺省 `matchMode` 的 v1 形状。
- 确认来源的 `api_case_generate` 消费 `run.apiMatchContext`。提取保留控制面分配的 UTF-8 十六进制接口键。设计按当前接口批次提供动作及约束，等待审核事件带 `resultSummaryJson.apiMatchDesignCoverage`。生成沿用单请求 YAML 与原冻结提取、设计，按全局 `orderNo` 回传 `resultSummaryJson.apiMatchCaseSources`。响应字段断言、请求补丁和逐条来源均经校验。设计缺口来自覆盖记录，跨请求顺序、状态和传值缺口来自确认上下文。
- 第一期 v1 用例来源能验证动作身份。约束 ID 缺少与冻结设计项的可验证关联，Worker 回传空 `constraintIds` 并保留 `constraint_not_covered`。早期设计已采用且含未核验的约束 ID 时，需重新生成并审核设计。
- 匹配来源提取递归检查必要请求和响应字段、对象与数组项。生成按设计顺序应用补丁，在最终索引验证结构、必要字段和补丁值。只有 4xx 用例明确执行的删除允许省略必填字段。raw 正文以完整 `data` 字符串提取，设计按其他实际参数覆盖，YAML `bodyText` 与冻结正文逐字一致。
- 匹配来源的提取、设计批次、修订、结果复核和生成共用冻结定义中的必填规则。提取描述中的“必传”保留为文本。2xx 补丁必须留下必填字段，仍按实际可选字段提供最小正向用例。路径参数始终存在，可通过替换非法值验证。已有自动设计若与冻结定义冲突，需要修订并重新采用。
- 设计和生成仍以阶段为重试边界。任一批失败时本阶段没有候选，重试读取新 attempt 的冻结配置并复用成功且有效的上游。已经生成的终态事件沿用 Worker outbox 重投。手动及历史快照缺省 `apiMatchContext`，按原有流程执行。

## 发布 Skill 与启用领取

在整合工作区使用本地 AI Worker 所连控制面的运行配置。该配置需指向目标技能库及其对象存储。先完成对应控制面版本和数据库结构准备。

1. 先部署识别两种领取能力及结果的控制面。使用默认 Skill 同步入口分别发布 `mtx-match-api-interfaces` 和 `mtx-capture-api-interfaces`。前者提供旧场景提示，后者提供纯捕获提示。 [默认 Skill 同步](../control-plane/skills.md#初始化与覆盖更新)
2. 分别回读两种 Skill 的 `SKILL.md`，核对相对路径、长度和 SHA-256。运行时用任务对应的技能清单和文件票据核对 `skillRevision`。
3. 用 `TESTING_AGENT_API_MATCH_CAPABILITIES=1` 启动 Worker。启用后声明 `api_interface_match/1.0`、`api_match_context/1.0` 和 `api_interface_capture/1.0`。旧 Worker 只会领取其支持的阶段。过渡版本中已用旧技能名派发的捕获尝试继续按 v1 领取和回传，控制面按冻结用途发布其统一配置候选。
4. 启用匹配后核对捕获候选的接口和理由，从采用后的配置继续普通 API 生成。回退时先停止派发，保留支持新捕获的 Worker 直到在途任务处理完成。

## 消费者验收

`apps/ai-worker/tests/unit/tasks/api_case_generate/match_wire/` 保存控制面 `c03729b5` 在隔离 SQLite HTTP 测试中实际返回的四组 `claim` 和 `snapshot`。材料、接口和账号均由控制面测试生成。设计阶段的模型夹具使用完整的现有 Worker 设计字段。消费者用真实快照解析、Skill 清单校验、阶段执行器和 HTTP 序列化，模型及签名下载使用模拟实现。

在 `apps/ai-worker` 运行：

```sh
uv run --locked --group dev python -m unittest -v \
  tests.unit.tasks.api_case_generate.test_match_integration \
  tests.unit.tasks.api_case_generate.test_match_scope \
  tests.unit.tasks.api_case_generate.test_match_request_structure \
  tests.unit.tasks.api_case_generate.test_match_required_workflow
uv run --locked --group dev python -m unittest discover -s tests -v
uv run --locked --group dev ruff check .
```

`match_request_alignment.json` 包含两端的请求校验对照，覆盖替换后移位、插入、覆盖、删除后恢复、负向删除和嵌套形态。`restore_removed_field` 只验证底层顺序补丁求值。首版正向设计的补丁只允许删除，最小正向用例保留所有必填字段。Worker 设计到生成的对照另外验证了先移除一条可省略的示例明细，再删除移位后明细的可选备注。该用例的 YAML 和来源旁路也通过了控制面 `7d29d9ee` 的生成及保存产物复验。

在固定版控制面的 `apps/control-plane` 下使用隔离配置运行同一夹具：

```sh
APP_CONF="$ISOLATED_CONTROL_PLANE_CONFIG" uv run --locked --extra dev python \
  "$WORKER_REPO/apps/ai-worker/tests/unit/tasks/api_case_generate/check_match_request_control_plane.py"
```

历史对照中 Worker 全量 619 项有 614 项通过、5 项集成用例跳过。历史控制面 `45fdddc4` 在隔离 SQLite 的匹配 HTTP 回归和请求对齐专项中通过 34 项，另通过 6 组两端共用的请求对照。用该版控制面的实际 raw 确认快照运行 Worker，模拟模型经实际 Worker sink 回传的提取、设计、生成及正式导入通过。真实 Skill 读回、模型语义质量及大目录线上延迟待集成验收。

`match_required_fields.json` 提供 Worker 执行器回归使用的冻结接口、提取产物和补丁，覆盖无标记必传字段、递归数组项、参数区及正负向删除。冻结定义决定 `expand` 可选，即使提取描述含“必传”，Worker 的 2xx 最小请求仍可删除该参数。在 `45fdddc4` 中同一请求会因该文字标记被拒绝。控制面设计、生成及保存复验集成时，应以这组输入验证同一冻结规则。控制面提供的[共用冻结请求夹具](../../apps/control-plane/tests/fixtures/api-match-frozen-requests.json)共 10 组结构和补丁对照，提取及请求校验的判定一致。
