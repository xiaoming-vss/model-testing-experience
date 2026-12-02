# 可追溯测试点生成

测试点阶段读取冻结的材料整理（`readable_requirement_material` 0.2）和测试范围风险分析（`test_scope_impact_risk` 1.0），采用有效答复及本期排除项。`mtx-generate-traceable-test-points` 只生成本期有依据且可判定的测试点，按功能项和场景分类并引用上游。业务澄清留在材料整理或范围分析，受其阻塞的目标暂缓。新生成和继续优化的 `traceable_test_points` 1.0 结果中 `coverageGaps` 固定为空数组。历史候选保留其原有缺口。见[控制面 ADR 0045](../control-plane/adr/0045-clarify-before-functional-test-points.md)。

Worker 将初稿交给独立会话，分别检查依据、整体覆盖和拆分。依据审查每批最多 10 点。Pi 审查者可按 Skill 委派。覆盖审查指出有依据且可判定的测试点遗漏。最多修订三次，全部审查通过时写入 `reviewStatus=independent_reviewed`，修订后仍有意见时记录 `independent_review_failed` 和 `reviewIssues` 供人工核查。人工修改后页面将审查状态重置为 `self_review_only`。

首次生成、重新生成及其自动审查修订省略 `confirmedCriteria`，Worker 在校验生成结果前清除模型误填的字段。「继续优化」中明确确认的条件或预期写进对应测试点的 `confirmedCriteria`。Worker 保留本轮输入原文与该测试点已有的确认，删除误填的值。模型改写已有确认且缺少本轮依据时，Worker 恢复该字段原值。自动审查修订使用上一版通过校验的确认值。独立审查读取本轮用户输入及原候选的确认。完整用例和历史用例归并从所选冻结版本读取确认内容，并按目标使用。详见[控制面 ADR 0044](../control-plane/adr/0044-confirmed-function-test-point-criteria.md)。

## 初稿按测试对象并发生成

首次生成或重新生成测试点时，按冻结范围分析的 `testObjects` 原顺序均匀拆为最多 3 个对象组，追加 1 个“跨组与公共规则”组。单次运行最多同时执行 2 个分组，少于 2 个对象时由单 Agent 生成。分组用于分派，测试范围仍按上游决定。

每组读取完整冻结材料及范围分析，使用独立 Agent、会话和 `module-runs/points-<dispatch>/<index>/` 工作目录。测试点的 `testObjectIds` 非空且归属同一个对象组时由该组负责，跨组或无对象引用的点归公共组。程序校验引用与归属，越界时在本组做有上限的修复。

所有组成功后按分组顺序合并，仅去掉除 ID 外内容完全相同的测试点，引用数组顺序不影响相同判断。平台统一分配 `tp-*` ID 并保留上游来源引用。校验合并候选后执行全局依据、覆盖与拆分审查。

后续审查修订复用合并候选及稳定 ID，保留未受影响内容，按下节增量复核，不重新生成所有组。用户对已有候选“继续优化”时保留原单 Agent 修订路径，避免重新分组和重编号改变已有身份。分组或必要审查失败时取消并等待其余在途协程退出，不发布部分结果；外层取消同样清理各组。

## 测试点生成进度

复用完整用例的 `moduleGeneration` 快照，新增可选 `stage`（旧数据缺省为 `detailed_cases`，测试点为 `case_names`）、`reviewRound`、`issueCount` 和条目 `pointCount`。测试点的阶段状态除 `running/merging/completed/failed/canceled` 外增加 `reviewing`、`revising`、`review_failed`；这三个状态只用于测试点，且各组初稿必须已完成。控制面按同一 attempt 保存，旧序号和其他阶段的快照不能覆盖当前进度。

页面区分“初稿分组已完成”和全局审查、后续增量复核；各组数量标为初稿测试点数，不代表修订后的最终数量。独立审查仍有问题时显示待人工核查，不把子任务完成误报为整阶段通过。进度复用运行中每 5 秒轮询，旧 Worker 和不足两对象的单 Agent 路径继续显示原加载提示。

## 修订后的增量复核

首次完整审查后，Worker 比较修订前后的测试点，按 ID 识别新增、修改和删除。依据复核处理新增、修改及仍有未解决意见的点。覆盖复核检查变更、未解决意见及直接相关测试点。相关范围由变更前后的模块、六类来源引用以及未解决意见的目标和引用确定。保留旧引用以检查移动或删除造成的覆盖丢失。

增量审查继续接收完整冻结材料和范围分析。覆盖审查接收变更前后的内容及相关测试点，删除带来的可判定目标遗漏使用 `targetType=missing`。整份候选仍执行结构和来源引用校验。

后续修订和复核只携带上一轮尚未解决的意见。若修订前后测试点没有实际变化，Worker 提前停止并保留意见，标记 `independent_review_failed`。仅调整顺序视为无变化。

控制面在候选回传、编辑和审批时按冻结输入校验结构和引用。完整用例按功能项分批读取测试点、来源和相关审查意见，使用历史测试点候选时也会读取其缺口。


## 审查并发与耗时

`config/platform.toml` 的 `[ai_worker.worker]` 可设置 `traceable_review_concurrency`（单次运行）和 `traceable_review_global_concurrency`（单个 Worker 进程内所有测试点审查共享），默认均为 4，允许 1–32。两项约束审查主 Agent 的并发；每个 Pi 审查主 Agent 还可同时启动最多 2 个子 Agent，因此不是所有模型请求的全局并发上限。通过 `python3 scripts/manage.py configure` 生成配置，重启 Worker 后对新运行生效；多进程或多台 Worker 的上限分别计算。调大前应考虑模型服务的限流和费用。首次审查与增量复核均使用各自独立 Agent 实例与会话，沿用既有并发额度及最多三次修订的上限。

Worker 日志以 `traceable_review_call` 记录任务、运行、调用阶段、状态、耗时毫秒和输入字符数，`traceable_review_round` 记录每轮的测试点数、调用数、去重后意见数、是否增量及两类审查的条目数。无变化停止时记录 `traceable_review_stopped`。调用耗时从模型请求开始计时。
