# MTX Agent 只读试点联调

- 日期：2026-12-15
- 状态：Linux 开发环境联调通过，未发布
- 负责人：平台工程维护者
- 来源：[客户端](../cli/README.md)、[授权与查询测试](../../apps/control-plane/tests/test_agent_api.py)、[契约核对](../../tests/test_agent_cli_sources.py)
- 关联规范：[授权边界](../control-plane/adr/0072-agent-cli-boundary.md)、[试点策略](../control-plane/adr/0073-agent-pilot.md)、[检查矩阵](../commands.md)

## 试点与交接

本次优先 Linux x86-64。平台维护者负责配置可信站点、数据库核对与授权策略。用户在 Studio 自主选择项目操作对，只允许获准数据进入外部模型。未交付签名根或安装器，开发机使用本地编译文件。适配 Windows 和 macOS 的凭据库与安装验证另行安排。

Control Plane 提供设备授权、PAT、撤销、授权历史和只读接口。部署前按唯一预发布基线核对新表，确认调度进程负责保留期清理。Studio 通过用户菜单与设备确认链接进入页面。CLI 仅使用指定站点和 profile 或单次标准输入 PAT。内部 Worker 和默认技能发布协议未变。

## 联调证据

在回环地址启动独立 Vite、控制面和 Chromium。控制面使用临时 SQLite，关闭常驻后台任务；另起 D-Bus 会话与临时 Secret Service。创建合成用户、一个项目、一次迭代、一个需求和一个测试集。写入 22 条功能用例并标记 1 条失效。流程未使用日常账号、已有业务库或外部模型。

| 场景 | 观察结果 |
| --- | --- |
| 浏览器授权 | 运行 auth login --no-wait，网页登录并核对设备码，勾选四项读取权限，auth resume 完成兑换，doctor 返回预期身份与七项命令 |
| 两种凭据检索 | 浏览器授权、网页签发并仅展示一次的 PAT 各走通身份、项目、迭代、需求列表与详情、用例列表与详情。两页去重后各 21 条，未返回失效编号 |
| 主动撤销 | CLI 退出后页面显示设备授权已撤销。窗口缩至 390 × 844，在网页撤销 PAT，下一次 CLI 请求退出 3 |
| 异常和边界 | 临时接口测试覆盖并发兑换、版本失效、到期、跨项目、成员降权、移除、限流、拒绝和保留期。Go 测试拒绝重定向、多余返回字段、非法分页和第二页无效响应 |
| 技能 | 用临时 CODEX_HOME 安装内置检索技能。安装测试验证重复安装及本地修改保护。未调用真实外部模型评估提示注入防护或报告质量 |

SQLite 与本地密钥环结果不覆盖 MySQL 多副本并发、企业 TLS、真实外部数据合规或制品签名。CLI 调用测试不代表已部署到任何用户站点。

## 检查记录

- CLI 运行 `go test ./...`、`go vet ./...`，三平台按 `go build -trimpath -buildvcs=false` 构建并检查 SHA-256。Linux 运行 0.2.0-dev。跨平台制品只编译，摘要用于本机比对，不等同于签名。
- 根目录运行 `python3 -m unittest discover -s tests -v`，102 项中 98 通过，4 项环境相关测试跳过。另运行文档检查和 Compose 配置校验，均通过。Kubernetes 模板检查 0 失败，4 项管理员配置占位告警。
- 控制面运行 `uv run --locked --extra dev python scripts/check.py --fast`，初次 2229 通过、2 失败、1 跳过。两处分别是授权入口未声明响应模型、枚举字段注释不完整。修正后重跑 Agent、基线、字段注释、OpenAPI 标签及架构测试，64 通过，1 项 MySQL 未选中。全量快速套件未在修正后重跑。Ruff 及 mypy 通过。
- Studio 分步运行 npm run verify 中的检查。按尺寸脚本收紧 AppShell 和工作区既有 CandidateStageWorkspace 的行数上限，未修改后者的实现。类型、ESLint、尺寸、主题、CSS、模块边界、Tailwind、生产构建和包体积通过。
- Studio 默认并发测试中途终止，降低并发后执行 `npm test -- --maxWorkers=3`，238 个测试文件共 1414 项全部通过。
