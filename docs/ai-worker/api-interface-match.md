# API 接口匹配与确认来源

控制面 ADR 0048 定义匹配、确认与三阶段派发。消费者基线为 `c03729b55d5e06e88b1f72c296b0b1eaeadea3e4` 的 `docs/control-plane/api-interface-match-contract.md`。

- `api_interface_match/match` 读取 `run.apiMatchInput`，从冻结材料提取场景、动作、依赖及证据。Worker 先在完整可见目录核对明确引用，再按动作词项在所有冻结仓库摘要中召回。比较调用最多每批 4 个动作、每动作 20 条摘要。对相同方法和路径的不同仓库记录分别保留身份。范围不完整、字面引用无法闭合、候选上限触发时保留对应缺口。
- 匹配调用使用任务专属会话，禁用工具。Worker 校验材料摘引及来源、动作和依赖闭合、候选身份和版本。目录中无对应记录的字面 ID 留在原文证据和缺口中。Worker 从已按清单校验的 `SKILL.md` 字节计算 `skillRevision`。回传 `configJson.apiInterfaceMatch`。控制面验证明确引用基数并派生匹配状态和预选。
- 确认来源的 `api_case_generate` 消费 `run.apiMatchContext`。提取保留控制面分配的 UTF-8 十六进制接口键。设计按当前接口批次提供动作及约束，等待审核事件带 `resultSummaryJson.apiMatchDesignCoverage`。生成沿用单请求 YAML 与原冻结提取、设计，按全局 `orderNo` 回传 `resultSummaryJson.apiMatchCaseSources`。响应字段断言、请求补丁和逐条来源均经校验。设计缺口来自覆盖记录，跨请求顺序、状态和传值缺口来自确认上下文。
- 设计和生成仍以阶段为重试边界。任一批失败时本阶段没有候选，重试读取新 attempt 的冻结配置并复用成功且有效的上游。已经生成的终态事件沿用 Worker outbox 重投。手动及历史快照缺省 `apiMatchContext`，按原有流程执行。

固定版控制面会根据仓库覆盖派生 `search_incomplete`。仓库完整但语义比较截断且候选为空时，Worker 回传 `limit_reached`，该版控制面的状态仍可能为 `unmatched`。集成时应保留缺口并核对状态推导。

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

`apps/ai-worker/tests/unit/tasks/api_case_generate/match_wire/` 保存固定提交在隔离 SQLite HTTP 测试中实际返回的四组 `claim` 和 `snapshot`。材料、接口和账号均由控制面测试生成。设计阶段的模型夹具使用完整的现有 Worker 设计字段。消费者用真实快照解析、Skill 清单校验、阶段执行器和 HTTP 序列化，模型及签名下载使用模拟实现。

在 `apps/ai-worker` 运行：

```sh
uv run --locked --group dev python -m unittest -v \
  tests.unit.tasks.api_case_generate.test_match_integration \
  tests.unit.tasks.api_case_generate.test_match_scope
uv run --locked --group dev python -m unittest discover -s tests -v
uv run --locked --group dev ruff check .
```

在独立 SQLite 应用中，将上述模拟模型经实际 Worker sink 产生的事件提交给固定提交的控制面，已通过匹配结果重放、确认、提取、设计、生成、正式导入及后续手动配置测试。这里验证了线上字段形状、控制面产物校验和状态推进。模型语义质量、大目录线上延迟、共享技能库同步与回读均待集成验收。同步及回读完成前，本地运行验收保持待完成。
