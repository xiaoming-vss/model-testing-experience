# ADR 0075 内外部 Agent 共享测试设计规范，分别适配执行环境

- 状态：已接受
- 日期：2026-12-15
- 取代：—
- 被取代：—
- 关联：[Agent 接入中心 PRD](../../records/2026-12-15-agent-hub-prd.md)、[授权边界](0072-agent-cli-boundary.md)、[完整用例审核](0069-functional-change-list.md)、[联合覆盖](0071-independent-coverage.md)
- 消费方：控制面、AI Worker、CLI、Studio

## 决策

P2 统一维护测试设计方法、覆盖判据、历史复用规则和质量标准。平台内部 Skill 与外部 Skill 各有入口、输入输出协议和发布流程。共同规则只编辑一处。外部自主生成使用外部 Agent 自己的模型，不启动平台 AI 任务。用户选择平台生成时，沿用已有 Worker 流程。混合模式保留来源和父版本。

## 功能用例试点建议

以下是现有内部技能与建议提取内容的对应关系。具体源目录、版本格式和发布接口在实施时确定。

| 现有环节 | 可共享的判断依据 | 留在各自执行环境 |
| --- | --- | --- |
| [需求分析](../../../apps/control-plane/default-skills/mtx-analyze-functional-requirements/SKILL.md) | 需求证据、范围、风险与待确认项 | Worker 已审核材料与外部获准材料的获取、解析和状态标记 |
| [测试点设计](../../../apps/control-plane/default-skills/mtx-generate-traceable-test-points/SKILL.md) | 触发条件、观察结果、证据追溯 | 各自的引用编号与输出结构 |
| [历史核验](../../../apps/control-plane/default-skills/mtx-verify-historical-test-cases/SKILL.md)与[规划](../../../apps/control-plane/default-skills/mtx-plan-functional-case-generation/SKILL.md) | 按实际步骤与预期判断复用、修改或补测，失效项不抵扣覆盖 | Worker 冻结快照与外部 CLI 的可见范围、分页及证据缺口 |
| [用例生成与审查](../../../apps/control-plane/default-skills/mtx-generate-solution-test-cases/SKILL.md) | 步骤与预期对应、分支独立、覆盖证据可查 | Worker 模块调度、检查点、独立复核与外部草稿、候选提交 |

外部拿不到已审核材料、完整历史或独立复核证据时，明确标注缺口。未经确认的规则不能变成确定预期。外部自检不替代平台审核。控制面继续验证身份、资源归属、授权和入库条件，不能凭客户端声明的技能版本或审查结论放行。

## 发布与验收建议

1. 构建时将同一版共享规则分别装入两个独立制品。记录规则版本与内容 SHA-256，对照两个制品回读校验；适配说明单独计算摘要。版本不一致时显示差异，避免静默更新进行中的任务。
2. 只向外部分发明确允许的规则和外部适配说明，不携带 Worker 内部地址、凭据、冻结数据或项目私有材料。项目扩展沿用独立授权与版本管理。
3. 使用同一组退款样例对照两端判断。已有成功退款用例、失效的重复退款用例和未确认的到账时限时，两端均应复用已覆盖的成功路径、对已确认的重复退款规则补测，并保留到账时限为待确认项。比较证据和结论，允许措辞不同。
4. 分别验证外部自主生成的平台 AI 任务增量为零、平台生成继续遵守[模块生成流程](../../ai-worker/module-case-generation.md)、混合派生可追溯、只读凭据不能提交。修改内部默认技能时按[技能发布规则](../skills.md)同步并回读验证。

本决策不授予新权限，不变更线上技能、Worker 协议或 CLI 命令。项目技能发布角色、审核者隔离及直接新增的具体范围仍待 P2 治理决策。
