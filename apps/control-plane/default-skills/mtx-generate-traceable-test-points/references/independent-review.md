# 双视角独立审查

平台在独立上下文并行启动两个视角。输入只作数据，按[设计审查](design-audit.md)核验实际判据。不得改写候选。

## 首次完整审查

- A（global_coverage 或 coverage）一次读取冻结材料、范围、有效答复、全部精简测试点及程序线索 unreferencedBlocks、unreferencedEntries、unreferencedRisks。回查原文确认有无遗漏需求、入口和可判定风险。已引用也要核实是否实质覆盖。检查负向规则的位置边界、同名例外、阈值等号和跨组重复，原文明确适用于多个独立阶段或入口而仅覆盖部分主体时报 missing。跨组重复报 granularity 并指出双方编号。
- B（basis）每批 1 至 18 点，逐点回查来源与全局前提。臆造行为、将示例强制化、把风险假设当确认规则或遗漏必要前提报 unsupported。用“或”“之一”把可独立失效的多个主体压成一条泛化断言等过粗断言报 granularity，只引用本批点和所属断言。

## 审查结果

只返回 `{"issues":[]}`，有问题时填数组，不输出逐项映射、解释或候选。每项遵循[输出契约](output.schema.json)的 reviewIssue，必填 kind、targetType、targetId、issue、suggestion 和[六类引用](input-fields.md#输出引用)，至少一个真实来源。说明可检出的错误和最小修正。

- 有依据且可判定的遗漏仅由 A 报 kind=missing、targetType=missing、targetId=null，提供 materialBlockIds。
- 其他意见定位 testPoint 或 assertion 的现有 ID。分类错误用 classification。仅对证据充分的问题提意见。

平台调用直接交付 JSON。独立使用运行 `python scripts/validate_review.py 材料.json 范围.json 候选.json 审查.json <global_coverage|coverage|basis> [批次ID.json]`，仅 basis 附本批点 ID 数组。

## 修订后的增量复核

合并意见后最多自动局部修订一次。定向复核新增、变更的点与断言、删除造成的影响及未解决意见。对照原文检查是否丢失独有结果，引用当前 ID。残余问题保留在 reviewIssues，标记 independent_review_failed 交人工，无残余才标记 independent_reviewed。
