# 功能测试链路排查：Skill 业务规则归属与编辑后的关联维护

- 日期为 2026-12-21。
- 状态为已完成代码整改、自动化回归与默认技能 S3 同步回读，待重启本地 Worker 及真实环境验收。
- 负责人为平台维护团队，涉及 Studio、控制面和 AI Worker。
- 来源为本次需求讨论、当前工作区实现、现有回归用例和内存样例验证。前三节保留排查时的行为、内存复现和当时的建议。现行处理见文末[整改落地对照](#四整改落地对照)。
- 关联依据包括 [ADR 0086 独立审核](../control-plane/adr/0086-functional-skill-review.md)、[ADR 0087 审核草稿](../control-plane/adr/0087-functional-review-draft.md)、[ADR 0088 定向复核](../control-plane/adr/0088-functional-target-recheck.md)、[ADR 0089 业务规则归属](../control-plane/adr/0089-functional-skill-inputs.md)。

## 结论与范围

**问题一：哪些规则仍由代码动态补充或直接裁决？** 主链路已有对应 Skill，但网页还会代用户追加业务要求，Worker 还会按关键词提升规则优先级、过滤或改写测试点。最值得先处理的是能改变用户意图、输入依据或候选正文的逻辑。

**问题二：手动编辑、删除和继续优化会同步哪些关联？** 用户应当保留直接编辑和删除的能力。当前平台能校验部分编号、引用和步骤，却不能保证修改后的业务含义依然匹配。采用新版本只切换本阶段，旧下游仍使用生成时的依据。继续优化会生成新候选，也不保证整条链路同步更新。

两个问题交叉在“谁决定删什么、谁负责维护关联”。用户决定删除或排除，Skill 理解业务影响，程序维护可确定的关联和版本。对无法确定的关系，应明确提示待复核。

本次覆盖需求评审、材料整理、历史需求关联、历史用例核验、测试范围风险分析、测试点、完整用例、派生图谱和正式用例库边界。其他测试类型尚未排查。[阶段定义](../../apps/control-plane/src/testing_agent/domain/generation_chain.py)中，历史用例核验是完整用例的可选输入。

| 证据类型 | 本文如何使用 |
|---|---|
| 内存验证 | 使用模拟输入调用现有函数或校验器，记录实际返回。通过产物校验不等于已完成网站保存、采用或导入 |
| 代码核对 | 从页面事件追踪到服务和 Worker，结合已有测试确认处理路径，未逐条执行真实业务操作 |
| 风险推断 | 多段代码共同指向的潜在后果，明确列出尚未实测的部分 |
| 建议 | 后续整改与验收标准，不代表当前平台提供了这些能力 |

## 一、业务规则与 Skill 的边界

### 1. 已经收敛的部分

此前已将已采用反馈提取和独立复核迁入[共享反馈 Skill](../../apps/control-plane/default-skills/mtx-resolve-adopted-feedback/SKILL.md)。范围分析、测试点的验收清单、风险映射、增量修订、缺口补齐与复核也已迁入[范围分析 Skill](../../apps/control-plane/default-skills/mtx-analyze-functional-requirements/SKILL.md)和[测试点 Skill](../../apps/control-plane/default-skills/mtx-generate-traceable-test-points/SKILL.md)。

完整用例由[规划](../../apps/control-plane/default-skills/mtx-plan-functional-case-generation/SKILL.md)、[生成与修订](../../apps/control-plane/default-skills/mtx-generate-solution-test-cases/SKILL.md)、[独立审核](../../apps/control-plane/default-skills/mtx-review-functional-test-cases/SKILL.md)分别负责业务判断。此前 DFMR 试跑表明，编号映射正确也可能选错观察时机。G155 曾被绑定到切片失败后的步骤，补充通用时机规则后才正确绑定到执行中的检查。详见[实测记录](../ai-worker/records/2026-12-21-dfmr-review-timing.md)。

### 2. 仍需处理的地方

| 位置 | 现有行为与风险 | 建议边界 |
|---|---|---|
| [网页答复模板](../../apps/studio/src/features/ai-testing/utils/functionalRevision.ts#L27) | 模板和提交逻辑会附加“未填问题保留待确认”等要求，可能随用户指令一起留存 | 网页提交问题 ID、问题、实际答复和额外要求。如何处置未答项由 Skill 定义，兼容历史模板 |
| [修订快照](../../apps/control-plane/src/testing_agent/services/generation_revision_snapshot.py#L102)与[阶段执行](../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/checkpoint.py#L110) | 同一要求经 instruction 和 revisionInstruction 两条路径传递。内存验证中，范围分析和测试点的最终输入各出现两次。材料整理、历史核验和完整用例也有双通道，未逐一实测 | 在构造模型输入时去除同一来源的重复要求，保留不同内容、附件和审计记录 |
| [确认规则索引](../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/confirmed_rules.py#L6) | 已确认范围描述中含“本轮”“答复”“取代”等词就可能被加入 effectiveDecisions，影响测试点和完整用例 | 明确的用户确认通过来源标识传递。普通范围描述保留原层级，由 Skill 判断适用条件 |
| [待确认材料处理](../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/pending_material.py#L24) | 对仅未确认的材料替换正文，可能移除引用、过滤测试点、重写名称或暂时排除判据。完整用例阶段会尝试还原为待确认 | 保留冻结原文和不确定状态。由 Skill 给出拆分、暂缓或澄清意见，程序阻止未确认内容被虚报为覆盖，展示变化原因 |
| [历史核验](../../apps/ai-worker/src/testing_agent_ai_worker/tasks/requirement_analysis/history_verification_stage.py#L112) | 综合核验全部相关影响、补测点留空等规则与[核验 Skill](../../apps/control-plane/default-skills/mtx-verify-historical-test-cases/SKILL.md#L40)重复 | 传模式、关联数据和输出契约，业务判断只维护一份 |
| [材料确认](../../apps/ai-worker/src/testing_agent_ai_worker/tasks/requirement_analysis/confirmation_coverage.py#L85)、[测试点覆盖](../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/coverage.py#L166)、[步骤证据](../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/step_evidence.py#L57) | 校验器既指出缺口，又给出具体业务修订方法。模型意见和程序提示可能描述同一缺口 | 程序返回缺口类型、目标、引用和客观差异，Skill 决定补写方式。保留用户可读错误 |
| [合并代表](../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/case_planning.py#L153)与[候选排序](../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/candidate_order.py#L21) | 功能点优先已有 Skill 约定，代码仍检查首项。中文操作词影响历史候选排序，排序本身不证明覆盖 | 保留冻结模块和引用一致性校验。检索只负责提名，业务等价与合并结论交给 Skill |

**内存复现。** 已确认描述“本轮询接口每分钟刷新一次”因包含“本轮”被当作优先决定。另一个样例中，混合引用确认块和未确认块的测试点被改名为“【模块】验证提交，生效”，只引用未确认块的另一点从投影中消失。原始冻结对象未被原地修改，后续使用的内容已变化。

**应继续留在代码中的工作。** 身份与权限、冻结输入、用户原话、Skill 加载、任务分派、工具边界、并发、超时恢复、版本与编号、Schema、引用完整性、证据序号、格式错误和必要的修复反馈。需求评审和图谱路径中看到的输入封装、文件交接及关系结构检查属于此类。收敛业务约束不意味着取消动态输入和校验。

## 二、编辑、删除和继续优化的实际行为

### 1. 先区分操作对象

| 操作 | 直接结果 | 不会自动发生的事 |
|---|---|---|
| 手动保存 | 未冻结且可用的非当前候选可以原位更新。当前、冻结或不可原位编辑的候选会派生新候选，保留原版 | 不自动采用、不重跑独立审核、不更新下游 |
| 删除候选内某个点或用例 | 属于编辑整份产物，保存时校验剩余内容 | 不自动推断本期排除，也没有统一的关联迁移 |
| 继续优化 | 按选中候选的冻结来源和本轮指令生成新候选，原候选保留 | 不自动改用刚切换的上游，不自动采用新结果 |
| 采用或采用并继续 | 采用切换当前阶段的版本。选择继续时另行派发下一阶段，派发失败不撤销已完成的采用 | 不级联替换所有下游，不直接修改正式库 |
| 清空当前采用 | 清除本阶段当前指向，候选另行管理 | 不等于删除候选或正式用例 |
| 拒绝或删除整个候选 | 当前采用版本受保护。拒绝改变可用状态，删除会移除候选记录并清理派生指针 | 不会自动把引用该候选的下游改绑到别的版本 |

依据包括[工作台保存与采用](../../apps/studio/src/features/ai-testing/components/CandidateStageWorkspace.tsx#L322)、[编辑与派生](../../apps/control-plane/src/testing_agent/services/generation_candidate_commands.py#L139)、[修订分支](../../apps/control-plane/src/testing_agent/services/generation_revision_application.py#L51)、[采用后续执行](../../apps/control-plane/src/testing_agent/services/generation_adoption_application.py#L266)及[清空当前](../../apps/control-plane/src/testing_agent/services/generation_current_clear.py)。

### 2. 各阶段关联如何变化

| 阶段 | 手动编辑和删除 | 继续优化及下游影响 |
|---|---|---|
| 需求评审 | 编辑阶段产物，保存时检查结构 | 基于原始需求、已有产物和指令修订。已有材料整理不会自行变化 |
| 材料整理 | [可视化编辑](../../apps/studio/src/features/ai-testing/components/ReadableRequirementMaterial.tsx#L24)只改说明或问题文字，不同步修改对应原文块 | 新候选需要采用。原历史关联、范围分析和测试点继续使用旧依据 |
| 历史需求关联 | 校验产物与冻结材料及来源是否匹配 | 可修订关联，已有历史核验不重算 |
| 历史用例核验 | [可视化入口](../../apps/studio/src/features/ai-testing/components/HistoricalCaseVerificationView/index.tsx#L117)主要改修订草稿。核验产物须与冻结规则、用例相符 | 可按冻结批次重新核验。已有完整用例和正式库不联动 |
| 测试范围风险分析 | 检查本版本的材料引用。删除风险项不会改写旧测试点的 riskIds | 按所选版本修订范围分析。新生成时需使用相容的来源组合 |
| 测试点 | 引用校验会拦截部分悬空 ID。手动保存把 reviewStatus 重置为 self_review_only，并清空整份 reviewIssues | 对旧版未排除条件重新建立映射，执行独立审核。没有可沿用条件时重新推导。旧完整用例不变 |
| 完整用例 | 维护部分步骤证据。不得直接修改 pendingTestPoints，带历史规划时核验结论和部分联合依据受保护 | 按模块修订、检查保留与删除声明、重建步骤证据。当前继续优化路径未执行首次生成同等的独立语义审核 |
| 用例图谱 | 依赖已采用完整用例的候选、快照、内容和来源版本 | 只切换测试点时，旧用例图谱仍可能对应当前完整用例。切换完整用例后只读取匹配该版本的图谱，无匹配时需生成 |
| 正式用例库 | 编辑、删除、标记失效均有独立入口 | 候选变化不会直接写正式库。导入需独立预览与确认，库内手改也不反向改写候选 |

**编辑入口更正。** 排查时，[工作台](../../apps/studio/src/features/ai-testing/components/CandidateStageWorkspace.tsx#L172)已对 `case_names` 和 `detailed_cases` 启用 `visualEditable`。当时可视化编辑缺少删点入口，删除完整用例也只过滤 cases 数组，未同步维护判据和意见。现已补齐[测试点操作](../../apps/studio/src/features/ai-testing/components/TraceablePointsView.tsx)、[用例操作](../../apps/studio/src/features/ai-testing/components/GeneratedCasesReviewView.tsx)和[草稿关联维护](../../apps/studio/src/features/ai-testing/utils/functionalDraft.ts)。

### 3. 测试点删除与修改的实测

内存样例中，P1 验证保存配置，P2 验证查看配置，G1 的判据是提交后保存成功，原本只关联 P1。按手动编辑后的自查状态调用[测试点校验器](../../apps/control-plane/src/testing_agent/domain/traceable_test_points.py#L50)和[阶段产物校验入口](../../apps/control-plane/src/testing_agent/services/generation_artifact_validation.py#L341)。

| 修改 | 结果 | 含义 |
|---|---|---|
| 删 P1，G1 仍指向 P1 | 拒绝 | 能拦截悬空引用 |
| 删 P1，清空 G1 的 pointIds，无排除原因 | 拒绝 | 手动保存不能直接留下这种未覆盖条件 |
| 删 P1，把 G1 交给 P2 | 通过 | 编号有效不代表查看操作可以验证保存 |
| 删 P1，清空关联并填写 exclusionReason | 通过 | 当前版本可以表达排除 |
| 删 P1，同时删 G1 | 通过 | 未要求对比旧版并解释消失的判据 |
| 保留 P1 编号，改成验证查看，G1 不变 | 通过 | 语义已变但旧映射仍在 |
| 测试点和验收条件全部清空 | 通过产物校验 | 未验证空产物能否完成下游生成 |

**继续优化也有边界。** [修订入口](../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/chain.py#L154)沿用未排除的验收目标，[审查流程](../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/traceable_review.py#L205)重建条件映射。只说删除某点，原判据仍可能被判为遗漏或转交其他点。旧排除项不会按原样进入回归目标集，需验证其跨版本留存。手改后的测试点 ID 相同，也不能据此认定原有确认内容仍适用。

[已采用反馈查询](../../apps/control-plane/src/testing_agent/repositories/functional_feedback.py#L19)读取同一需求文档版本下符合条件的生成和修订指令，不从手改前后的正文差异提取决定。因此手删不等于长期排除。明确说明“本期不测”并采用相应候选，后续才有机会将该范围决定作为反馈继承。

### 4. 完整用例的证据错位实测

样例中 G1 绑定 C1 的第 1 步“提交”，预期“保存成功”。通过 [editing 模式](../../apps/control-plane/src/testing_agent/domain/acceptance_evidence.py#L5)验证。

| 操作 | 实际结果 |
|---|---|
| 只改标题 | 原证据保留，状态仍为 mapped |
| 修改预期 | 证据跟随同号预期更新，标为 needs_review |
| 在提交前插入“打开页面” | G1 仍指向第 1 步，文字变成“打开页面”，标为 needs_review。正确的提交已移至第 2 步 |
| 删除 C1，保留原证据 | 拒绝保存 |
| 留下指向已删除用例的旧审核意见，或在有效来源外再加一个不存在的测试点 | 无历史规划的样例可通过。带冻结历史规划时另有[覆盖引用检查](../../apps/control-plane/src/testing_agent/domain/functional_coverage.py#L6)，不能推广为所有路径均通过 |

[完整用例继续优化](../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/detailed_batches.py#L452)要求通过 removedCases 声明删除，校验原用例保留、模块判据和步骤编号，再[重建证据](../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/step_evidence.py)。如果删除唯一证据且没有其他有效承接，可能无法发布。首次生成内的自动修订与用户点击“继续优化”是两条路径，前者有定向复核，后者不能假设会继承或复核所有旧意见。

### 5. 切换和删除整个版本的区别

假设测试点 V1 已生成完整用例 C1，图谱 A1 来自 C1。此时手动删除一个点并采用测试点 V2，当前测试点变为 V2，C1 仍依据 V1，A1 仍对应 C1。对 C1 继续优化仍沿用 V1。要让删除体现在完整用例中，需要显式选择相容的新来源生成并采用，再按需生成图谱、预览导入。

切换上游本身不等于来源损坏，见[采用回归测试](../../apps/control-plane/tests/test_generation_candidate_adoption.py#L97)。但若进一步删除 V1，[候选删除逻辑](../../apps/control-plane/src/testing_agent/repositories/generation_candidate_storage.py#L265)会物理删除记录并清除派生指针，而[来源追溯](../../apps/control-plane/src/testing_agent/services/generation_source_resolution.py#L141)仍按来源清单和特定协议下的修订父版本读取候选。拒绝来源也可能使其不再满足[可用状态检查](../../apps/control-plane/src/testing_agent/domain/generation_source_closure.py#L169)。

**风险推断。** 若仍被引用的祖先缺失或不可用，下游正文可能仍能看到，但后续采用、继续优化、[图谱读取](../../apps/control-plane/src/testing_agent/services/generation_candidate_relations.py#L209)或[正式导入](../../apps/control-plane/src/testing_agent/services/generation_current_import_source.py#L72)可能因来源无法验证而受阻。没有对真实数据执行删除或拒绝，尚需隔离环境的端到端验证。

## 三、建议的整改顺序与验收标准

| 优先级 | 工作项 | 可验证的完成条件 |
|---|---|---|
| P0 | 保护被引用的版本 | 删除、拒绝前列出受影响的下游和修订分支。阻止破坏追溯的操作，或保留可验证快照。切换采用仍允许保留旧分支 |
| P0 | 区分手动删除与程序过滤 | 允许用户直接删点。共享条件只解除当前关联。独占条件提供转交、保留待覆盖、本期排除三种处理，记录理由。未确认材料不得静默导致已确认目标消失 |
| P0 | 防止步骤错位和同 ID 语义漂移 | 插入、删除、排序后按稳定标识或明确差异找回原步骤。无法确定时不计为已覆盖。修改目标后列出受影响判据，不直接清空无关意见 |
| P0 | 清除关键词提权和重复输入 | 普通“本轮询”文本不进入用户决定。同一优化要求在一次输入中只出现一次，独立补充和附件保留 |
| P1 | 补齐继续优化的关联维护 | 复核有变化的目标及受影响关系，保留未解决意见。明确排除能在同版后续生成中追溯，普通删除不会被推断为永久排除 |
| P1 | 提示下游版本差异 | 切换采用时展示旧下游所用的实际依据，提供增量更新入口。用户确认前不覆盖下游人工修改，不写正式库 |
| P1 | 统一业务规则来源与页面入口 | 清理重复提示，提供可视化单条编辑、删除和影响预览。手动和 AI 路径共用引用与版本校验 |
| P2 | 增加跨阶段回归 | 覆盖共享与独占条件、已确认与待确认混合、删除最后一项、同名改义、历史复用、修订父版本、图谱及导入预览 |

优先级为本次排查建议。建议先用隔离数据验证“被引用旧候选被删除”和“步骤重排后证据错位”，再决定版本保护与关联维护的具体实现。以上记录不授权执行删除、自动采用或导入。

## 四、整改落地对照

以下为整改后的处理。原建议中的“保留待覆盖”未采用。人工删除只解除当前项与共享判据的关联，独占判据明确排除并记录原因。

| 优先级 | 工作项 | 已落地的处理与依据 |
|---|---|---|
| P0 | 引用保护 | 采用槽、下游清单、修订父版本和在途任务阻断删除与拒绝，解除引用后可清理。[ADR 0090](../control-plane/adr/0090-candidate-references-and-revisions.md) |
| P0 | 删除和待确认材料 | 可视化删除前预览影响。保留材料原文和状态，阻断仅凭待确认内容声明可执行覆盖。[ADR 0091](../control-plane/adr/0091-functional-edit-evidence.md) |
| P0 | 步骤错位和同编号改义 | 步骤优先按 ID 定位，旧证据按唯一文本对定位。改义或无法定位时标记复核，保留无关意见。[ADR 0091](../control-plane/adr/0091-functional-edit-evidence.md) |
| P0 | 关键词和重复输入 | 取消范围关键词提权，修订要求去重，保留独立补充与附件。网页只提交实际答复。[ADR 0090](../control-plane/adr/0090-candidate-references-and-revisions.md) |
| P1 | 继续优化 | 保留明确排除，完整用例仅复核变化目标并合并意见。[ADR 0092](../control-plane/adr/0092-functional-revision-and-upstream-drift.md) |
| P1 | 下游版本差异 | 提示上游切换或清空，用户可确认生成新候选，旧下游仍可按原依据读取。[ADR 0092](../control-plane/adr/0092-functional-revision-and-upstream-drift.md) |
| P1 | 规则和入口 | 业务修补交给技能，程序校验冻结引用。支持单条编辑、删除和证据重绑。[ADR 0092](../control-plane/adr/0092-functional-revision-and-upstream-drift.md) |
| P2 | 跨阶段回归 | 已串联候选编辑、采用切换、图谱读取、导入预览和引用解除。[验收记录及技能摘要](2026-12-21-functional-traceability-verification.md) |

本分支合入 `dev` 后，5 个变更默认技能（共 61 个文件）已完成本地真实 S3 同步并逐文件回读核对路径、大小与 SHA-256。待重启本地 AI Worker 加载新代码后，在隔离 MySQL、真实浏览器和真实 LLM 上验证并发、交互与业务判断。
