# 可追溯测试点生成

[测试点技能](../../apps/control-plane/default-skills/mtx-generate-traceable-test-points/SKILL.md)读取冻结材料 `readable_requirement_material` 0.2 和[范围分析](test-scope-analysis.md) `test_scope_impact_risk` 2.0，采用适用的答复与排除决定。业务澄清留在上游，缺少判据的目标暂缓。见 [ADR 0093](../control-plane/adr/0093-functional-pipeline-v2-assertions.md)。

`traceable_test_points` 2.0 的 `testPoints` 每项含 `id`（tp-N）、`module`、`dimension`、`title`、`entry`、`precondition`、`basis`、非空 `assertions` 及六类引用 `materialBlockIds`、`testObjectIds`、`impactAreaIds`、`riskIds`、`materialQuestionIds`、`scopeQuestionIds`。每条断言以 `tp-N.aM` 标识，`check` 写可独立判定的短结果，`materialBlockIds` 是所属点依据的非空子集。明确排除时写 `exclusionReason`，待复核时可用 `needsReview`、`reviewReason`，两种状态互斥。继续优化直接修订点和断言，保留未变身份。

首次生成、重新生成及其自动审查修订省略 `confirmedCriteria`，Worker 在校验生成结果前清除模型误填的字段。「继续优化」中明确确认的条件或预期写进对应测试点的 `confirmedCriteria`。Worker 保留本轮输入原文与该测试点已有的确认，删除误填的值。模型改写已有确认且缺少本轮依据时，Worker 恢复该字段原值。自动审查修订使用上一版通过校验的确认值。独立审查读取本轮用户输入及原候选的确认。完整用例和历史用例归并从所选冻结版本读取确认内容，并按目标使用。详见[控制面 ADR 0044](../control-plane/adr/0044-confirmed-function-test-point-criteria.md)。

## 初稿按测试对象并发生成

首次生成或重新生成测试点时，按冻结范围分析的 `testObjects` 原顺序划分连续非空组。每个对象的权重为入口数、来源块数和直接关联风险数之和，至少为 1。2 至 5 个对象分为最多 3 组（不超过对象数），6 个及以上固定分为 4 个对象组，选择最大组权重最小的切分。末尾追加 1 个“跨组与公共规则”组。单次运行默认最多同时执行 4 个分组，可在本地 config/platform.toml 中将 `ai_worker.worker.point_draft_concurrency` 设置为 1 至 32，Helm 对应 `config.worker.point_draft_concurrency`。少于 2 个对象时由单 Agent 生成。分组用于分派，测试范围仍按上游决定。

初稿分组与自动修订直接使用已下载技能的起草和自查规则正文，关闭模型工具。若所需规则文件不全，则沿用原有的本地技能加载方式。

对象组读取裁剪后的材料和范围，只负责分派对象及其 `entries`。公共组只负责跨对象流转与风险，不重复单对象检查。各组使用独立会话和工作目录。程序合并候选，统一签发测试点和断言编号，并计算未引用材料块 `unreferencedBlocks`、入口 `unreferencedEntries` 和风险 `unreferencedRisks`。线索供审查定位，存在引用不能证明实际覆盖。

后续审查修订复用合并候选及稳定 ID，保留未受影响内容，按下节增量复核，不重新生成所有组。用户对已有候选“继续优化”时保留原单 Agent 修订路径，避免重新分组和重编号改变已有身份。分组或必要审查失败时取消并等待其余在途协程退出，不发布部分结果；外层取消同样清理各组。

## 测试点生成进度

复用完整用例的 `moduleGeneration` 快照，新增可选 `stage`（旧数据缺省为 `detailed_cases`，测试点为 `case_names`）、`reviewRound`、`issueCount` 和条目 `pointCount`。测试点的阶段状态除 `running/merging/completed/failed/canceled` 外增加 `reviewing`、`revising`、`review_failed`；这三个状态只用于测试点，且各组初稿必须已完成。控制面按同一 attempt 保存，旧序号和其他阶段的快照不能覆盖当前进度。

页面区分“初稿分组已完成”和全局审查、后续增量复核；各组数量标为初稿测试点数，不代表修订后的最终数量。独立审查仍有问题时显示待人工核查，不把子任务完成误报为整阶段通过。进度复用运行中每 5 秒轮询，旧 Worker 和不足两对象的单 Agent 路径继续显示原加载提示。

## 修订后的增量复核

按[独立审查协议](../../apps/control-plane/default-skills/mtx-generate-traceable-test-points/references/independent-review.md)并行执行两个视角，均只返回 `issues` 数组。

- 全局审查（`global_coverage` 或 `coverage`）一次读取冻结材料、范围、三类线索和全量精简测试点。核对遗漏需求、入口和风险，逐处检查负向要求与同名例外、阈值等号和跨组重复。重复使用 `granularity`，同一功能域跨组出现近义模块名时用 `classification` 建议统一归并。
- 依据审查（`basis`）每批最多 18 点。将示例当强制规则、无依据的预期、风险假设冒充确认行为和缺失全局前提报 `unsupported`。单条断言混合多个独立失败报 `granularity`。

`reviewIssues[].targetType` 为 `testPoint`、`assertion` 或 `missing`，遗漏目标的 `targetId` 为 null。全局审查、依据审查和局部修订均使用全量冻结材料。修订时按当前全部测试点中模块首次出现的顺序传入已有模块词表，每个模块关联的测试对象 ID 去重并排序，供修订和新增点复用。合并后最多自动局部修订一次，定向复核新增或变更的点、删除影响及未解决意见。整份结果重新校验身份和来源。独立审查通过标记 `independent_reviewed`，残余意见保留在 `reviewIssues` 并标记 `independent_review_failed` 交人工。人工编辑后重置为 `self_review_only`。

“继续优化”的旧候选、附件提示和完整产物输出要求只用于生成新候选。自动局部修订以新候选为基线，用户要求仅供审查意见指向的点只读参考，用于摘录或保留 `confirmedCriteria`。首次修订和校验重试都只返回补丁。省略被意见指向的点表示删除，平台按原顺序保留其余未返回的点。

局部候选包含意见指向的点。若同一条 `classification` 意见提及多个已有模块，还会带上这些模块中的其他点。仅因归并纳入的点可以省略，或只将 `module` 改为该意见提及的另一已有模块，修改其他字段会被拒绝。

## 审查并发与耗时

参照[平台配置模板](../../config/platform.example.toml)，在本地配置的 `[ai_worker.worker]` 下设置 `traceable_review_concurrency`（单次运行）和 `traceable_review_global_concurrency`（单个 Worker 进程内各任务的测试点审查、历史核验、完整用例审核及局部修订共享），默认均为 4，允许 1–32。两项约束审查主 Agent 的并发；每个 Pi 审查主 Agent 还可同时启动最多 2 个子 Agent，因此不是所有模型请求的全局并发上限。通过 `python3 scripts/manage.py configure` 生成配置，重启 Worker 后对新运行生效；多进程或多台 Worker 的上限分别计算。调大前应考虑模型服务的限流和费用。首次审查与增量复核均使用各自独立 Agent 实例与会话，沿用既有并发额度。

Worker 日志以 `traceable_review_call` 记录任务、运行、调用阶段、状态、耗时毫秒和输入字符数，`traceable_review_round` 记录每轮的测试点数、调用数、去重后意见数、是否增量及两类审查的条目数。无变化停止时记录 `traceable_review_stopped`。调用耗时从模型请求开始计时。

历史分阶段实测见[原始需求覆盖与用例执行深度验证](records/2026-12-14-functional-source-depth.md)。
