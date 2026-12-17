# MTX CLI 开发入口

- 状态：现行
- 负责人：CLI maintainers
- 最近复核：2026-12-15
- 复核周期：每季度
- 适用范围：`apps/cli/`
- 变更/废弃：遵循[规范变更检查清单](../../docs/agents/domain.md#规范变更检查清单)。

先读[根目录规则](../../AGENTS.md)、[上下文](../../docs/cli/README.md)和 [ADR 0072](../../docs/control-plane/adr/0072-agent-cli-boundary.md)。按[命令矩阵](../../docs/commands.md#cli)验证。保持客户端离线构建，契约变更同步验证控制面和 Studio。禁止将浏览器接口作为 Agent 回退路径。
