# P2.2 平台阶段生成与同授权取消验收

- 日期：2026-12-15
- 状态：0.4.0 源码及隔离联调通过，未发布至日常站点
- 负责人：平台工程维护者
- 来源：[CLI 使用说明](../cli/README.md)、[授权与命令契约](../cli/contract-v1.md)
- 关联规范：[派发与取消](../control-plane/adr/0078-agent-platform-generation.md)、[验证命令](../commands.md#cli)

## 已验证

Linux x86-64 二进制通过回环 HTTP 连接临时控制面和 SQLite。使用合成需求及个人模型连接，依次列出连接、发起材料整理、重放请求、查询进度及限时等待。等待超时后原任务仍在队列。原授权取消成功，等待返回非零。第二次发起使用新 UUID，模拟完成后读取到未采用的候选正文。

[工作流测试](../../apps/control-plane/tests/test_generation_candidate_workflow_e2e_api.py)验证同用户其他 PAT 无法重放、查看进度或取消，浏览器任务无法接管，提交前失去授权会回滚。Worker 领取并开始任务后取消，迟到成功回传仅得到协议确认，无新增候选。失败时只返回分类。重复取消幂等，成功后取消返回冲突。

[授权页测试](../../apps/studio/src/features/agent-hub/pages/AgentHubPage.test.tsx)验证默认不勾选、发起与取消独立、无执行权限时禁止勾选。临时 MySQL 8.4 验证补表及重复执行。三方契约、Go 测试与静态检查、Studio 构建及包体检查通过。

## 待验证

Windows x86-64 和 macOS arm64 仅交叉编译。未升级现有站点数据库，未重新签发真实 LDAP 写权限，未调用付费模型。外部生成回传、审核、澄清、优化和采用不在本次范围内。
