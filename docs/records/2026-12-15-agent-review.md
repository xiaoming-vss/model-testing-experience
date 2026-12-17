# P2.4 外部自检与修订验收

- 日期：2026-12-15
- 状态：0.6.0 源码及临时环境联调通过，日常站点未升级
- 负责人：平台工程维护者
- 来源：[使用说明](../cli/README.md)、[命令契约](../cli/contract-v1.md)
- 关联规范：[外部自检决策](../control-plane/adr/0080-agent-candidate-self-check.md)、[验证命令](../commands.md#cli)

## 已验证

Linux x86-64 CLI 经回环 HTTP 和临时控制面操作合成需求。功能范围、测试点和完整用例均经过首次自检、关键问题暂停、模拟用户转述、准备修订、提交与子版本读取。每个新候选都需重新自检。测试通过用户接口显式采用前两阶段的修订结果，以便验证下游。完整用例未自动采用或导入。

[工作流测试](../../apps/control-plane/tests/test_generation_candidate_workflow_e2e_api.py)在 SQLite 和临时 MySQL 8.4 各执行三轮连续修订，验证第四轮被拒、旧内容不变、错误快照被拒、重放不产生额外子候选，以及无自检权限和无外部生成权限时的边界。[停止条件测试](../../apps/control-plane/tests/test_agent_review.py)验证上游归属、未知问题、重放和用户决定。[Studio 组件](../../apps/studio/src/features/ai-testing/components/CandidateSelfCheck.tsx)按版本展示回答来源，不将模型推断或对话转述标为已认证的人工作证。

## 使用边界

只验证合成数据和模拟问答。未签发真实 LDAP 写权限，未使用真实外部模型评估问题质量，未发布私有安装包。Windows x86-64 和 macOS arm64 仅交叉编译。升级旧站点时先补建自检表，再升级客户端和 Studio。原授权保持既有权限。
