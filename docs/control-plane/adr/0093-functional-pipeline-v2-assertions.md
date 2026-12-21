# ADR 0093 功能测试生成全链路 v2.0：结构化测试点内嵌断言与去重编排

- 状态：已接受
- 日期：2026-12-21
- 取代：[ADR 0058 功能验收条件与步骤证据](0058-functional-acceptance-evidence.md)
- 被取代：—
- 消费方：控制面、AI Worker、Studio、功能测试默认技能
- 关联：[定向复核](0088-functional-target-recheck.md)、[业务规则归属](0089-functional-skill-inputs.md)、[引用保护](0090-candidate-references-and-revisions.md)、[编辑与步骤证据](0091-functional-edit-evidence.md)、[修订复核与上游版本差异](0092-functional-revision-and-upstream-drift.md)

## 背景

在 v1.0 功能测试生成链路中，测试点阶段在起草前执行独立的前置验收条件清单提取（`build_inventory`：按原文单元每批 16 项分批提取 + 全量查漏），产出顶层 `acceptanceCriteria`（`G1..Gn`，含 `context`/`action`/`expected`）。在复杂需求（如 DFMR，119 个材料块）实测中，该机制暴露出四个结构性问题：

1. **抽象层级倒挂**：前置 `acceptanceCriteria` 已包含初态、动作与预期，粒度细于测试点并接近用例步骤；测试点再将其压缩为长句，完整用例又重新展开为步骤，同一业务内容被反复改写。
2. **多层重复分析**：范围分析已通读材料，测试点每次非修订生成仍重读 10 遍材料建清单（占总耗时约 47%）；按物理块盲切导致同义规则反复提取且严格字符串合并率为 0；4 个起草分组全量接收膨胀清单，导致初稿审查意见中约 68% 为跨组重复测试点。
3. **输出截断风险**：后置覆盖审查需回填全部 `G` 编号的 `matches`/`excluded` 映射表，大清单容易触达模型输出上限。
4. **双轨状态维护复杂**：测试点与隐藏 `acceptanceCriteria` 分离，人工编辑和完整用例规划需维护跨点归属与同步状态机。

## 决策

全链路升级至 `v2.0` 契约，不保留 v1.0 兼容路径，彻底移除独立前置 `acceptanceCriteria` 清单、顶层 `coverageGaps` 及 `coverage-supplement` 补丁流程，使各阶段回归逐层细化与单一真相源：

1. **阶段 2（`test_scope_impact_risk` 2.0）承接原文块全覆盖闭环**：
   - `testObjects[]` 新增必填 `entries: string[]`（非空，适用入口/界面/观察点）和 `exclusions: string[]`（明确排除项）。
   - 顶层新增必填 `nonTestableBlocks: Array<{ blockId, reason }>`。
   - 程序强制校验：`testObjects`/`impactAreas`/`risks`/`openQuestions` 引用的 `sourceBlockIds` 与 `nonTestableBlocks` 互斥，且并集覆盖全部冻结 `materialBlocks`。AI Worker 仅在存在漏网块或冲突块时触发最多 1 次定向增量核销。
2. **阶段 3（`traceable_test_points` 2.0）改为结构化测试点内嵌断言**：
   - 删除顶层 `acceptanceCriteria` 与 `coverageGaps`。
   - 每个 `testPoint` 使用结构化字段：`id`（`tp-N`）、`module`、`dimension`、`title`、`entry`、`precondition`、`assertions[]`（每项含 `id: tp-N.aM`、`check`、`materialBlockIds`，可选 `exclusionReason`、`needsReview`、`reviewReason`）、`basis`、可选 `confirmedCriteria` 及六类上游引用。`assertions` 表达可独立判定的结果断言，不写操作步骤剧本。
   - 测试点编排收敛为 4 步：① 按 `testObjects` 并发起草（裁剪每组无关材料块，公共组仅承接跨对象流转与风险）；② 程序合并、签发编号并计算 `unreferencedBlocks` / `unreferencedEntries` / `unreferencedRisks` 三份漏网线索；③ 一轮并行双视角独立审查（1 次全局查漏与跨组去重审查 + 每批 25 点的依据与断言粒度审查）；④ 至多 1 轮局部修订与针对变更/新增点的定向复核，残余意见以 `independent_review_failed` 交人工处理。
   - 取消继续优化中的 `previous_criteria` 与 `恢复 G1` 正则解析，统一直接基于 `testPoints` 与内嵌 `assertions` 修订。
3. **阶段 4（`functional_detailed_cases` 2.0）按 `assertionId` 追踪步骤证据与历史复用**：
   - 用 `assertionEvidence` 替代 `acceptanceEvidence`，每条记录对应唯一 `(assertionId, pointId)`，保留 `mapped`、`historical`、`excluded`、`pending`、`needs_review` 状态及 `stepIds` 重定位/重绑机制。
   - 用例生成使用 `assertionSteps`（替代 `criterionSteps`），模块独立审核返回 `verifiedAssertions`（替代 `verifiedCriteria`）与 `triggerSteps`。
   - 历史用例复用与部分覆盖在 `historicalCaseFindings` 中按 `coveredAssertionIds` 举证，未覆盖断言直接派发补测。
4. **Studio 保留脑图树图并直接编辑内嵌断言**：
   - 阶段 3 保留现有 React Flow 四级横向树图（`需求 → 模块 → 场景 → 测试点`），未选中节点展示简洁 `title` 与断言数，选中节点在原位详情卡片中展示并编辑 `title`、`entry`、`precondition` 与 `assertions[]`；XMind 导出将非排除 `assertions` 作为测试点子主题。

## 消费与清理

- 规范契约源位于 `apps/control-plane/src/testing_agent/domain/requirement_schemas/` 与 `traceable_test_points.py`，通过 `python3 scripts/sync_contract_copies.py` 同步到 AI Worker 与默认技能。
- 同步删除 AI Worker `coverage.py`、`remaining_goals.py` 及默认技能 `references/coverage-inventory.md`、`references/coverage-supplement.md` 等废弃实现。
- 完整实施与验收计划见 [2026-12-21 功能测试生成全链路 v2.0 实施计划](../../records/2026-12-21-functional-pipeline-v2-plan.md)。
