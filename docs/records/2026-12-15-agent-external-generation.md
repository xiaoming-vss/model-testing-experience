# P2.3 外部功能链候选验收

- 日期：2026-12-15
- 状态：0.5.0 源码及隔离联调通过，尚未发布到日常站点
- 负责人：平台工程维护者
- 来源：[使用说明](../cli/README.md)、[授权与命令契约](../cli/contract-v1.md)
- 关联规范：[外部功能链提交](../control-plane/adr/0079-agent-external-generation.md)、[验证命令](../commands.md#cli)

## 验收结果

Linux x86-64 CLI 通过回环 HTTP 连接临时控制面，使用合成需求和专用 PAT。从已采用的需求材料开始，依次领取范围分析、测试点、完整用例的规则与输入。三个阶段分别验证了空对象拒绝、原编号纠错重交、相同文件重放、候选正文回读。前两阶段通过测试平台的用户接口显式采用后再进入下一阶段。完整用例保留在候选池，未导入正式库。

[工作流测试](../../apps/control-plane/tests/test_generation_candidate_workflow_e2e_api.py)在 SQLite 和空 MySQL 8.4 上运行。已验证同用户另一授权不可接管、只读令牌不可提交、无用例读取权不能领取或提交完整用例。替换已采用的范围分析后，旧测试点尝试失效。错误引用、重复 JSON 键和伪造独立审核均未产生候选。外部流程前后 Worker 队列总数相同。

[接入中心](../../apps/studio/src/features/agent-hub/pages/AgentHubPage.test.tsx)验证默认不勾选、无执行权限时禁用和数据出站提示。CLI 仅在显式申请时请求外部权限。规则按随控制面发布的默认 Skill 文件白名单加载，不调用 Worker 脚本。

## 边界

用合成产物验证平台流程，未对真实模型生成质量或真实 LDAP 写授权作出结论。Windows x86-64 与 macOS arm64 仅交叉编译。独立审核、用户澄清、优化、采用和导入均未向外部 Agent 开放。
