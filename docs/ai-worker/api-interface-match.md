# API 接口匹配与确认来源

控制面 ADR 0048 定义匹配、确认与三阶段派发。当前联调验收使用控制面 `7d29d9ee9e45703433c168edce050298cf46fd2c` 的 [API 接口匹配契约](../control-plane/api-interface-match-contract.md)。`45fdddc4024fe1b0c30ae53ed2f3f3c8b03f82dd` 保留作历史对照。

- `api_interface_match/match` 读取 `run.apiMatchInput`，从冻结材料提取场景、动作、依赖及证据。Worker 先在完整可见目录核对明确引用，再按动作词项在所有冻结仓库摘要中召回。比较调用最多每批 4 个动作、每动作 20 条摘要。对相同方法和路径的不同仓库记录分别保留身份。范围不完整、字面引用无法闭合、候选上限触发时保留对应缺口。
- 匹配调用使用任务专属会话，禁用工具。Worker 校验材料摘引及来源、动作和依赖闭合、候选身份和版本。目录中无对应记录的字面 ID 留在原文证据和缺口中。Worker 从已按清单校验的 `SKILL.md` 字节计算 `skillRevision`。回传 `configJson.apiInterfaceMatch`。控制面验证明确引用基数并派生匹配状态和预选。
- 确认来源的 `api_case_generate` 消费 `run.apiMatchContext`。提取保留控制面分配的 UTF-8 十六进制接口键。设计按当前接口批次提供动作及约束，等待审核事件带 `resultSummaryJson.apiMatchDesignCoverage`。生成沿用单请求 YAML 与原冻结提取、设计，按全局 `orderNo` 回传 `resultSummaryJson.apiMatchCaseSources`。响应字段断言、请求补丁和逐条来源均经校验。设计缺口来自覆盖记录，跨请求顺序、状态和传值缺口来自确认上下文。
- 候选的 `differences[].fieldPath` 可省略。给出时必须是能在该候选实际送模的摘要中解析的 JSON Pointer。候选目录之外的直接字面引用保存在材料证据中。
- 缺口按容器校验归属。动作级缺口省略 `actionId` 时使用所在动作的证据与约束范围。场景级和顶层缺口省略 `actionId` 时使用所指场景的范围。
- 第一期 v1 用例来源能验证动作身份。约束 ID 缺少与冻结设计项的可验证关联，Worker 回传空 `constraintIds` 并保留 `constraint_not_covered`。早期设计已采用且含未核验的约束 ID 时，需重新生成并审核设计。
- 匹配来源提取递归检查必要请求和响应字段、对象与数组项。生成按设计顺序应用补丁，在最终索引验证结构、必要字段和补丁值。只有 4xx 用例明确执行的删除允许省略必填字段。raw 正文以完整 `data` 字符串提取，设计按其他实际参数覆盖，YAML `bodyText` 与冻结正文逐字一致。
- 匹配来源的提取、设计批次、修订、结果复核和生成共用冻结定义中的必填规则。提取描述中的“必传”保留为文本。2xx 补丁必须留下必填字段，仍按实际可选字段提供最小正向用例。路径参数始终存在，可通过替换非法值验证。已有自动设计若与冻结定义冲突，需要修订并重新采用。
- 设计和生成仍以阶段为重试边界。任一批失败时本阶段没有候选，重试读取新 attempt 的冻结配置并复用成功且有效的上游。已经生成的终态事件沿用 Worker outbox 重投。手动及历史快照缺省 `apiMatchContext`，按原有流程执行。

当前固定版控制面在比较截断且评估为空时发布 `search_incomplete`。无截断且评估为空时发布 `unmatched`。动作级缺口只影响所属动作，控制面在发布候选和冻结确认范围前校验归属。

统一接口配置设置 `scenarioGraph` 时，首轮仅依据材料识别目标和已明确的动作。Worker 再搜索整份已授权的冻结目录，按显式引用、动作相关性、资源路径及标识符字段线索寻找可能的前置接口。依赖细化每场景最多 20 条提示，总量按场景轮转限制为 80 条，随后仍按既有动作比较预算执行。提示仅供校对，原文证据仍来自材料，目录不完整或状态无法核验时保留缺口。

两个材料阶段共用依赖边约定。边从先行动作指向后续动作，端点在当前输出的全局动作范围内解析，允许跨场景，边的 `sourceBlockIds` 来自冻结材料。数据边描述传值，顺序边描述先后，二者均省略 `constraintId`。状态边可用 `constraintId` 关联后续动作所声明的前置条件。状态边缺少可执行证据或精确约束链接时，运行时前置仍按[接口配置契约](../control-plane/api-interface-config-contract.md)等待核验。

材料阶段通过结构校验并建立唯一标识索引后，Worker 在同一次修复提示中给出可判定的证据、动作来源、依赖和缺口错误位置。提示使用 JSON Pointer 和固定规则文本，各类错误合计最多展示 20 项并报告其余数量。模型修复后重新通过同一校验，Worker 只从冻结材料填入已验证的证据定位器。

候选比较按动作绑定目录、版本、证据、明确引用和前置条件。修复提示同时列出输出字段和对应的输入目录位置，复用 20 项诊断上限。每批最多调用三次。如果最后一轮校验只发现同批其他动作的候选被串用，每个受影响动作在全新会话中使用自己的冻结输入再比较一次。字段指针以该动作实际提供的候选摘要为准。隔离结果必须通过相同校验，无候选时须说明未匹配缺口。合批保留末轮校验有效的其他动作结果、受影响动作原有缺口和 Worker 生成的缺口，通过校验后继续后续批次。

任务最多有 150 个动作。材料分析与可选的依赖细化各最多调用三次，每个非空比较批最多调用三次，隔离比较再增加受影响动作各一次。单批至多 7 次，整次 Worker 匹配至多 270 次。任一批无法通过时任务失败。在统一接口配置中，显式重试用新请求 UUID 和失败的 `retryAttemptId` 复用基准配置，由控制面重新冻结本次输入，从材料分析开始。已完成的终态回传继续使用 outbox。

## 发布 Skill 与启用领取

在整合工作区使用本地 AI Worker 所连控制面的运行配置。该配置需指向目标技能库及其对象存储。先完成对应控制面版本和数据库结构准备。

1. 从仓库根目录把匹配 Skill 单独复制到临时发布目录，用控制面同步命令写入目标库。

   ```sh
   match_skill_stage="$(mktemp -d)"
   cp -R apps/control-plane/default-skills/mtx-match-api-interfaces "$match_skill_stage/"
   (cd apps/control-plane && APP_CONF="$CONTROL_PLANE_CONFIG" uv run --locked python -m testing_agent.cli.skills "$match_skill_stage")
   ```

2. 在目标控制面 `GET /v1/projects/{projectId}/skills` 找到 `filename=mtx-match-api-interfaces`、`isDefault=true` 的记录。用其 `skillSpaceId` 调用 `GET /v1/projects/{projectId}/skills/{skillSpaceId}/download`，保存为 `$MATCH_SKILL_ZIP`。核对 ZIP 清单只有 `mtx-match-api-interfaces/SKILL.md`，再比较读回字节的 SHA-256。

   ```sh
   unzip -Z -1 "$MATCH_SKILL_ZIP"
   unzip -p "$MATCH_SKILL_ZIP" mtx-match-api-interfaces/SKILL.md | sha256sum
   sha256sum apps/control-plane/default-skills/mtx-match-api-interfaces/SKILL.md
   ```

3. 匹配技能读回通过后，用 `TESTING_AGENT_API_MATCH_CAPABILITIES=1` 启动指向兼容控制面的 Worker。该值启用 `api_interface_match/1.0` 与 `api_match_context/1.0`，默认请求仅发送 `workerId`，兼容严格拒绝额外字段的旧控制面。回退前关闭控制面派发开关，等在途任务排空，并移除 Worker 的能力开关。
4. 集成任务领取后，核对 Worker 通道 `GET /internal/ai-worker/tasks/{taskId}/skills/mtx-match-api-interfaces?workerId=...` 的清单路径为 `SKILL.md`。从对应 `/files/{fileId}` 票据读取对象，核对清单大小、SHA-256、源文件及完成结果的 `skillRevision`。按控制面的 `enabled` 和 `generation_enabled` 顺序完成匹配、确认及自动三阶段的真实模型验收。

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
