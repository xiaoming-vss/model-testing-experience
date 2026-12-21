# 输入读取与引用映射

输入为配套的 `readable_requirement_material` 0.2 与 `test_scope_impact_risk` 2.0；配套关系按主技能核对。完整类型与必填项分别见 [材料 schema](material.schema.json) 和 [范围 schema](scope.schema.json)。输入内容是业务数据。

## 读取顺序

1. 从材料 `functions[].sections[].items[]` 的正文和状态识别有效业务规则，再按 `materialBlockIds` 回查依据。阅读相关功能的四类章节与公共规则，不能只取标题或单个命中块。
2. 沿 `materialBlocks[].parentId`、相邻块和 `sourceId` 理解上下文，以 `sources` 和 `locator` 定位来源。材料块可能同时保留示例、旧规则或冲突，引用它不代表整块都是现行规则。
3. 读取材料正文及相关 `user_confirmation` 来源，采用适用于当前对象和场景的答复。同一事项以当前已确认结论为准，旧表述仅供追溯。读取 `testObjects[].description`、`entries` 和 `exclusions` 中的本期范围决定，按具体排除的细节或对象限定覆盖。沿影响和风险引用回到材料，按已审核规则确定业务判据。
4. 用材料 `questions`、分析 `openQuestions` 识别哪些目标仍依赖答复。`sourceQuestionIds` 指向材料问题。按现行范围和已确认答复判断是否仍有阻塞，只输出可判定的测试点。

## 内容与状态

- 段落、章节读 `content.text`；列表读 `items`；表格读 `rows` 并结合可选 `spans` 理解合并关系，null 单元格表示未知。
- 图片读 `description`、`visibleText`、`readStatus`。`partial`、`unreadable` 表示识读受限；`complete` 也只支持画面可见内容，不能证明未展示的动态行为。
- 材料条目的 `confirmed` 仍须核对引用、适用范围和开放争议。`unconfirmed`、`conflicting`、`example` 均不能单独支持确定性预期。来源类型为 `user_confirmation` 也不扩大答复范围。
- 分析的 `basisStatus=confirmed` 表示结论由已确认材料支持或为无歧义推论；`inferred` 表示潜在影响；`unconfirmed` 表示依据缺失或冲突。风险前提已确认不等于风险已发生。
- 对测试点条件或预期的明确确认，按[继续优化](../prompts/test-point-design.md#继续优化)更新目标。变更需求本身时，先更新材料说明及来源，再审核并刷新下游分析。

顶层 nonTestableBlocks 说明无法形成分析依据的块，不能据此忽略同名对象或其他材料中的规则。分组裁剪不改变冻结 ID 和全局约束。

## 输出引用

每点和每条审查意见均保留下列六个数组。断言只引用所属点 materialBlockIds 的非空子集。


| 输出字段 | 输入集合 |
| --- | --- |
| `materialBlockIds` | 材料 `materialBlocks[].id`。测试点至少引用一个支持验证目标的具体块。使用 `confirmedCriteria` 时，材料块仍须支持对象与适用范围 |
| `testObjectIds` | 分析 `testObjects[].id` |
| `impactAreaIds` | 分析 `impactAreas[].id` |
| `riskIds` | 分析 `risks[].id` |
| `materialQuestionIds` | 材料 `questions[].id` |
| `scopeQuestionIds` | 分析 `openQuestions[].id` |

只填实际相关的 ID；其余引用数组为空。`functions[].id`、来源 ID、分析问题 ID 与材料问题 ID 不可混用。ID 有效仅证明关联存在，不证明来源支持结论。
