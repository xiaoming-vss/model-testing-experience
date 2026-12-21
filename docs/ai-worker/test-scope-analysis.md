# 功能测试范围分析

功能测试生成链的“测试范围风险分析”阶段读取已审核的材料整理 JSON（`readable_requirement_material` 0.2），生成 `test_scope_impact_risk` 2.0：`testObjects`、`impactAreas`、`risks`、`openQuestions` 和 `nonTestableBlocks`。分析识别业务对象、影响与风险，不独立确立业务规则；记录材料明确的 API 入口，不推测技术调用链。测试点和详细用例生成仍须以材料和明确用户答复核对业务条件与预期。

每个 `testObjects` 条目必填非空 `entries`（如列表展示、筛选下拉、API 或事件触发）和 `exclusions`（明确排除项，无则为空数组）。按[ADR 0093](../control-plane/adr/0093-functional-pipeline-v2-assertions.md)，四类分析条目引用的 `sourceBlockIds` 与 `nonTestableBlocks[].blockId` 必须互斥，并集恰好等于冻结材料全部 `materialBlocks[].id`。不可测试块逐项提供 `{blockId, reason}`。仅在发现漏引或归属冲突时，Worker 至多执行一次定向增量核销，再校验整份结果。仍不闭合时不能通过校验。

条目用 `sourceBlockIds` 关联材料块，问题可用 `sourceQuestionIds` 关联原有问题；`basisStatus` 区分 `confirmed`、`inferred` 和 `unconfirmed`。Worker 校验新输出结构、内部 ID 以及可取得的输入材料引用。控制面在保存和审核新版产物时校验同一结构和可取得的冻结材料引用。结构和引用校验不能证明模型判断的语义正确。

分析阶段的新增业务答复需要先补充到材料整理并审核，再作为已确认事实；分析修订不能把不在材料中的答复当成已确认依据。旧格式分析结果不再受支持，使用下游阶段前需要重新生成并审核测试范围风险分析。系统默认技能从控制面技能库按需下载，技能更新按[技能同步流程](../control-plane/skills.md)执行。

范围分析核对关键状态、权限、可观察结果和规则交叉，只在答复会改变本期验收时生成 `openQuestions`。已明确的排除范围写入对应对象的 `exclusions`，并移除相应问题。上游确认的答复和分析中的范围决定随冻结快照传给测试点。见[控制面 ADR 0045](../control-plane/adr/0045-clarify-before-functional-test-points.md)。

## 跨阶段答复

[已采用反馈协议](../control-plane/adr/0062-adopted-functional-feedback.md)将同一文档下已采用的用户反馈与旧产物隔离。材料整理单独识别用户确认来源，范围分析要求继承的材料块逐项有引用，独立判断操作条件、结果、例外和影响。未确认项不当作产品预期。测试点全局审查用未引用风险线索核对有判据的遗漏，未决风险暂缓。对已有决定的更正不修改旧快照。未参与业务确认的格式指令不作为功能依据。

同一文档有多份已采用反馈时，先逐项抽取，再由另一会话从最新决定反向核对。复合答复仅取代不再适用的子句，排除决定限定原问题的维度。两次调用均校验原文引文与反馈标识。解析策略版本参与确认来源摘要，旧材料继续可读，新一轮重新判断有效决定。
