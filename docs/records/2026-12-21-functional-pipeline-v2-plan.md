# 功能测试生成全链路 v2.0 重构实施计划

- 日期：2026-12-21
- 状态：实施中
- 负责人：平台维护团队
- 来源：DFMR 复杂需求实测复盘（2026-12-21）及架构评审结论
- 关联：[ADR 0093 功能测试生成全链路 v2.0](../control-plane/adr/0093-functional-pipeline-v2-assertions.md)、[测试范围分析](../ai-worker/test-scope-analysis.md)、[可追溯测试点](../ai-worker/traceable-test-points.md)、[按模块并发生成完整用例](../ai-worker/module-case-generation.md)

## 1. 目标与约束

- 彻底消除测试点前置独立清单导致的抽象层级倒挂、四层重复分析（清单提取占总耗时 47%、跨组重复占 R1 意见 68%）与大输出截断风险。
- 不保留 v1.0 历史候选与旧字段兼容分支；遵循 Change Hygiene 同步删除旧模块、旧规则文件与死代码。
- 保留两项核心工程能力：阶段 2 原文块全覆盖闭环校验、阶段 4 步骤级断言证据链（`assertionEvidence`）及历史复用部分覆盖；阶段 3 前端保留 React Flow 脑图树图展示并在节点详情卡片与 XMind 导出中承接结构化字段与内嵌 `assertions`。

## 2. 四阶段契约（v2.0）

1. **阶段 1（`readable_requirement_material` 0.2）**：保持不变。
2. **阶段 2（`test_scope_impact_risk` 2.0）**：
   - `testObjects[]` 新增 `entries: string[]`（非空）与 `exclusions: string[]`。
   - 顶层新增 `nonTestableBlocks: Array<{ blockId, reason }>`。
   - 程序级不变量：`covered ∩ ignored == ∅` 且 `covered ∪ ignored == all_material_block_ids`。
3. **阶段 3（`traceable_test_points` 2.0）**：
   - 删除顶层 `acceptanceCriteria` 与 `coverageGaps`。
   - `testPoints[]` 必填：`id`（`tp-N`）、`module`、`dimension`、`title`、`entry`、`precondition`、`assertions[]`（`{id: "tp-N.aM", check, materialBlockIds, exclusionReason?, needsReview?, reviewReason?}`）、`basis`、六类引用；可选 `confirmedCriteria`。
   - `reviewIssues[].targetType` 为 `"testPoint" | "assertion" | "missing"`。
4. **阶段 4（`functional_detailed_cases` 2.0）**：
   - `cases[]` 生成期使用 `assertionSteps: Record<assertionId, stepIndex>`，保留 `stepIds` 与 `sourcePoints`。
   - `historicalCaseFindings[]` 复用/修改项新增 `coveredAssertionIds: string[]`。
   - 顶层使用 `assertionEvidence[]` 替代 `acceptanceEvidence[]`：每项含 `assertionId`、`pointId`、`check`、`materialBlockIds`、`status`（`mapped | historical | excluded | pending | needs_review`）、`evidence[]`（`{caseId, step, stepId, action, expected, reviewReason?}`），可选 `historicalCaseId`、`exclusionReason`、`reviewReason`。

## 3. 并行子任务切分（零文件重叠）

所有并行子任务均从已提交 M1（ADR 0093 + 本计划 + 规范 v2.0 Schema 与 `traceable_test_points.py` 及其同步副本）的 `feat/functional-pipeline-v2` 分支切出：

| 子任务 | 目录边界（独占） | 核心交付与验收命令 |
| --- | --- | --- |
| **W1: Control-Plane (`cp-v2`)** | `apps/control-plane/src/**`（不含已同步的 `requirement_schemas/*.json` 与 `traceable_test_points.py` 除非需补丁）、`apps/control-plane/tests/**` | 更新 `test_scope_analysis.py`（块覆盖闭环）、重构 `point_edits.py`、`acceptance_evidence.py` → `assertionEvidence`、`functional_coverage.py`、服务层校验与全部控制面单测；执行 ruff + mypy + pytest |
| **W2: Default Skills & Docs (`skills-v2`)** | `apps/control-plane/default-skills/**`、`docs/ai-worker/*.md`、`tests/test_default_skills.py` | 更新 5 个功能测试默认技能，删除 `coverage-inventory.md` 与 `coverage-supplement.md`，更新 `docs/ai-worker/{test-scope-analysis,traceable-test-points,module-case-generation}.md`；执行技能单测 + `scripts/check_docs.py` + `scripts/sync_contract_copies.py --check` |
| **W3: AI Worker (`worker-v2`)** | `apps/ai-worker/**`（不含 M1 已同步的 `traceable_test_points.py` 与 schema 副本） | 删除 `coverage.py`、`remaining_goals.py`；重构阶段 2 增量块核销、阶段 3 并发起草 + 机器漏网线索 + 双视角独立审查 + 至多 1 轮局部修订与定向复核、阶段 4 `assertionSteps` / `verifiedAssertions` / `assertionEvidence` 与历史复用；执行 ruff + `unittest discover` |
| **W4: Studio (`studio-v2`)** | `apps/studio/**` | 更新范围视图展示 `entries`/`exclusions`/`nonTestableBlocks`；保留测试点 React Flow 脑图树图（节点展示 `title` 与断言数、原位详情卡片编辑结构化字段与 `assertions`、XMind 导出断言子主题，移除 `gaps`）；切换 `functionalDraft.ts`、`FunctionalDraftControls.tsx`、`CoverageAudit.tsx`、`GeneratedCasesReviewView` 至 `assertionEvidence`；执行 `npm run verify` |

## 4. 合并与 DFMR 对比验收标准

各子任务全部通过自身检查并合回 `feat/functional-pipeline-v2` 后，执行仓库级检查（`sync_contract_copies.py --check`、`check_docs.py`、默认技能同步与 SHA-256 校验），并用同一份 DFMR 冻结材料（119 块、`deepseek-flash`）做实测对比：

- 阶段 3 LLM 调用 ≤ 12 次（旧基线 33 次）、墙钟耗时 ≤ 8 分钟（旧基线 22m48s）、截断次数 = 0；
- 阶段 2 材料块覆盖率 100%，阶段 4 非排除断言步骤/历史证据完整率 100%；
- 人工核验 5 个关键边界：状态展示与筛选双入口（不含统一等待中及已移除阶段）、旧内容项排除不误伤“语义标注”分类、心跳恰好 5 分钟临界不超时、总开关关闭假设 `R-11` 不写成产品确认、无无依据断言。
