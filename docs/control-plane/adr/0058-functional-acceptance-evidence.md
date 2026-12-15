# ADR 0058 功能验收条件与步骤证据

- 状态：已接受
- 日期：2026-12-14
- 取代：—
- 被取代：—
- 关联：[ADR 0057](0057-functional-case-review.md)

## 决策

测试点候选顶层增加可选的 `acceptanceCriteria`。每个条件的 id 在本次冻结输入内唯一，context、action、expected 分别表达适用入口和初态、触发动作、一个判据。materialBlockIds 提供原始依据，pointIds 关联本轮可追溯测试点。明确排除的条件保留 exclusionReason。未能关联的范围内条件须作为覆盖缺口显式报告，不能以审查通过交付。

完整用例候选的 `acceptanceEvidence` 按冻结条件归组。每个 evidence 条目包含 assertionId、assertion、caseId、step、action 和 expected。判据编号由所属条件编号和组内序号组成。一个操作结果包含多个可独立失败的判据时分别绑定，多个判据可以共享同一操作。无法核实的证据附 reviewReason，并把组标为 needs_review。序号从 1 开始，对应同一条用例的操作和同号预期。程序验证来源、范围、编号和位置，模型审查实际语义。候选映射表示设计证据，并非业务执行结果。

## 消费与发布

控制面、AI Worker 及默认技能同步更新测试点 Schema。先升级控制面读取能力，再发布技能和 Worker。既有候选不补造证据。Studio 在用例详情按 ID 展示判据与同号步骤，正式用例导入仍读取 cases 的业务字段。历史用例复用不产生新的执行证据。没有新增用户确认节点、HTTP 接口或数据库迁移。
