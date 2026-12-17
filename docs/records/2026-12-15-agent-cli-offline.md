# MTX CLI 离线工程与 v1 契约验收

- 日期：2026-12-15
- 状态：P0 工单 02、03 验收通过，未发布
- 负责人：CLI maintainers
- 来源：[工程](../../apps/cli/README.md)、[契约](../cli/contract-v1.md)、[共享样例](../../tests/fixtures/agent_v1.json)
- 关联规范：[ADR 0072](../control-plane/adr/0072-agent-cli-boundary.md)、[验证命令](../commands.md#cli)

## 交付和复核

1. CLI 的 Go 1.27.4 临时工具链使用 GOPROXY=off、GOTOOLCHAIN=local、CGO_ENABLED=0。执行 go generate、go test、go vet 以及命令矩阵中的 trimpath 构建均通过。将 go.mod、cmd、internal 单独复制到空目录后重跑测试和构建，Linux amd64 二进制逐字节一致，SHA-256 为 `2d5e86e7345f3b903673f5e31935357788910cea49e955ea3d46ef1018c297d6`。Windows amd64 和 macOS arm64 交叉编译成功，仅核对文件格式。
2. 控制面核对七个现有 GET 来源及所属项目解析链。现有服务按用户检查，未来须叠加 Agent 授权过滤。CLI 生成的目标只允许 /v1/agent 下七项查询，当前执行均返回 8。不存在浏览器接口回退。
3. Studio Node 与控制面 Python 环境分别使用实际二进制输出的 v1 结构校验 44 个样例，结果一致。覆盖七个查询、授权决定、设备轮询、PAT、撤销和失败结构。拒绝多余认证头、下载链接、跨权限类型、重复配对和越界分页。该结果是自动化契约复核，没有替代实际页面或服务联调。
4. 根目录执行 python3 scripts/check_docs.py、python3 scripts/generate_agent_contract.py --check 和 python3 -m unittest tests.test_agent_cli_sources tests.test_agent_cli_contract tests.test_documents，文档与生成检查通过，14 项测试通过。原有六个应用的入口和依赖保持不变，未启动部署环境。

尚未完成试点环境选择、签名根配置、安装器和凭据存储实测。产物为本地未签名开发版。P1 再接入真实授权、查询服务和执行命令。
