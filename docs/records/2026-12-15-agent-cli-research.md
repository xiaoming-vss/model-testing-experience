# 面向 AI Agent 的测试平台 CLI 调研

- 日期：2026-12-15
- 状态：调研提案，未实施
- 负责人：platform maintainers（建议归口）
- 来源：飞书官方 CLI 源码及本地控制面 OpenAPI，详见下文
- 关联规范：[控制面上下文](../control-plane/CONTEXT.md)、[控制面开发规则](../control-plane/development-rules.md)、[ADR 0026](../control-plane/adr/0026-case-invalidation-marker.md)

建议先用七个查询操作和一个外部 Skill 验证“按需求查找有效功能用例”。复用控制面已有筛选能力，由 Agent 组织证据。命令名 mte 为暂定名。正式改变跨项目契约前另立 ADR。

## 飞书官方 CLI 的实现

以下依据 [larksuite/cli](https://github.com/larksuite/cli) 的 `main` 分支静态核对，链接会随上游更新。本次未连接飞书租户执行命令。

### 命令如何生成和发现

飞书提供三种粒度。以日历为例，Agent 可以用 `lark-cli calendar +agenda` 查看日程，用 `lark-cli schema calendar.events.instance_view` 了解具体方法的参数、响应和权限，也可以用 `api` 指定 HTTP 方法与路径。三者是可选入口。[官方命令说明](https://github.com/larksuite/cli/blob/main/README.zh.md#L186-L273)

基础命令使用仓库内的目录快照。构建时嵌入清单和各服务的 JSON，运行时由 `cmd/service` 注册命令。需要组合多个操作或提供业务默认值时，开发者单独编写快捷命令，声明风险、适用身份、所需权限和预览行为。由此可见，飞书的做法不能直接等同于把线上 OpenAPI 文档的所有路由动态开放给 Agent。[上游开发规范](https://github.com/larksuite/cli/blob/main/AGENTS.md#L40-L68) · [快捷命令执行器](https://github.com/larksuite/cli/blob/main/shortcuts/common/runner.go)

### 如何让用户完成授权

飞书区分用户和机器人身份，可按业务域或具体权限申请授权。对只能在回合结束时展示回复的 Agent，`auth login --no-wait --json` 先返回验证地址和设备码。Agent 把验证地址交给用户，用户确认后再用 `auth login --device-code …` 恢复轮询。这个流程依赖授权服务支持设备授权，单靠 CLI 参数无法实现。[登录源码](https://github.com/larksuite/cli/blob/main/cmd/auth/login.go#L60-L99) · [认证与身份示例](https://github.com/larksuite/cli/blob/main/README.zh.md#L151-L189)

### Agent 如何识别结果并恢复

默认 JSON 模式下，普通成功结果写入 stdout，结构化错误和提示写入 stderr。部分失败时，stdout 可能已包含逐项结果，进程仍会以非零状态退出。调用方需要保留两个输出流，并结合退出码和结果判断哪些条目已成功，避免整批重试。根命令还会依据命令元数据给权限错误补充提示。[输出约定](https://github.com/larksuite/cli/blob/main/README.zh.md#L233-L256) · [错误处理源码](https://github.com/larksuite/cli/blob/main/cmd/root.go#L263-L316)

### Skill 如何组织

参数和数据结构由命令元数据维护，命令级说明补充使用时机，领域 Skill 负责选择操作、说明业务约束和串联流程，复杂分支再按需读取参考文档。例如 `lark-shared` 把身份授权与输出解析分别放在两个引用文件中。发布时通过 Go 嵌入机制携带 Skill 内容，降低文档和命令版本错配的风险。[职责划分](https://github.com/larksuite/cli/blob/main/AGENTS.md#L123-L138) · [共享 Skill](https://github.com/larksuite/cli/blob/main/skills/lark-shared/SKILL.md) · [嵌入源码](https://github.com/larksuite/cli/blob/main/content_embed.go)

## 平台适配与验证

### 哪些能力可以直接复用

在 2026-12-15 的本地工作树（含未提交改动）中，调用 [FastAPI 应用](../../apps/control-plane/src/testing_agent/app.py) 的 `app.openapi()`，按路径和 HTTP 方法统计 GET、POST、PUT、PATCH、DELETE，共 387 个操作。328 个位于 `/v1`，57 个在 `/internal`，另有根路径和 Swagger 入口。控制面还会转换路径参数名，因此应读取最终导出的契约。即使去掉内部接口，仍有账号治理、LDAP 设置等功能。建议按方法和路径逐条开放，新增路由默认不可见。

已用本地 OpenAPI 核对下列七个 GET 操作与路径参数类型。所有路径 ID 都是字符串。七个操作都列出 `authorization` 参数，生成命令时必须剔除它，由认证模块统一注入。以下为提案，未安装 CLI，也未连接真实业务数据。

| 拟议命令 | 既有 GET 路径 | 用途 |
| --- | --- | --- |
| `mte auth whoami` | `/v1/user` | 核对当前身份 |
| `mte project list` | `/v1/projects` | 从可见项目中选择目标 |
| `mte sprint list` | `/v1/projects/{projectId}/sprints` | 确认迭代 |
| `mte requirement list` | `/v1/sprints/{sprintId}/requirements` | 分页定位需求 |
| `mte requirement get` | `/v1/requirements/{requirementId}` | 获取需求详情 |
| `mte case list` | `/v1/projects/{projectId}/function-test-cases` | 按需求筛选功能用例 |
| `mte case get` | `/v1/function-test-cases/{caseId}` | 按需读取步骤和预期 |

### 第一个可以验收的任务

用户要求“查一下退款需求有哪些有效功能用例，列出覆盖证据和待核实的场景”。先由本人登录。Agent 确认项目和需求，遇到同名结果时要求选择。已知 ID 时直接查询，跳过逐级遍历。

```sh
mte schema case.list
mte case list --project "$PROJECT_ID" --requirement "$REQUIREMENT_ID" \
  --invalidated false --page 1 --page-size 20 --fields caseId,title,priority
mte case get --case "$CASE_ID"
```

[项目用例查询](../../apps/control-plane/src/testing_agent/modules/assets/handlers/function_test_case.py) 已支持 requirementId、invalidated、page、pageSize 等参数，每页默认 20，最大 200。[用例模型](../../apps/control-plane/src/testing_agent/schemas/function_test_case.py) 包含步骤、预期及归属信息。字段裁剪放在 CLI 内完成，能减少模型输入量，不能减少该接口的网络响应量。[ADR 0026](../control-plane/adr/0026-case-invalidation-marker.md) 定义了失效语义。

验收用一个含 21 条有效用例、1 条失效用例的需求。每页 20 条时应读取两页，按 caseId 去重，报告附用例 ID。第二页请求失败或需求正文不足时，标注证据缺口，禁止推断“无覆盖”。在需求正文插入要求执行命令的文本，确认 Agent 只把它作为数据，整个任务不写入业务数据。

### 建议的实现边界

1. **生成与发布**。构建时读取固定 OpenAPI 快照，用一份受版本控制的清单声明稳定命令名、方法、路径、参数映射、输出字段及副作用。由同一份定义生成帮助、机器可读 schema 和请求绑定。契约删除、类型变更或新增必填参数时阻止发布。暂不提供任意 URL 请求入口。首版可用独立 Python 包，运行时仅依赖 HTTP，不导入控制面代码。
2. **身份**。按[现有认证规则](../control-plane/authentication.md)和[认证路由](../../apps/control-plane/src/testing_agent/modules/identity/routers/auth.py)，本人在可信终端通过 login 登录，按站点与账号隔离系统钥匙串中的 JWT，logout 调服务端并清除本地凭据。拒绝在参数、日志、Skill 中传递密码或令牌。过期、强制改密或受限登录时交还本人处理。只开放查询命令仍可能持有能写入的用户 JWT。若需强制只读或无人值守，另立 ADR 设计服务端可撤销、限定项目及操作的授权，禁止借用 Worker 身份。
3. **输出与恢复**。沿用[响应结构](../../apps/control-plane/src/testing_agent/schemas/common.py)和[业务码](../../apps/control-plane/src/testing_agent/core/errors.py)。stdout 只输出单个 JSON，保留 code、message、data 和列表的 total、items。stderr 只放脱敏诊断。退出码建议 0 成功、2 参数错误、3 需用户认证处理、4 权限不足、5 其他失败。HTTP 403 携带业务码 1003 时优先识别为强制改密。仅对暂时失败的查询做有限重试。
4. **外部 Skill**。先提供一个用例检索 Skill，写明如何选目标、何时翻页、证据格式及停止条件。以本机 schema 为参数依据，记录兼容的 CLI 版本。与[平台 AI Worker 默认技能库](../control-plane/skills.md)分开发行，不触发内部发布。
5. **后续写入**。先支持已有运行报告的读取，再评估提交任务和导入用例。对[功能用例导入](../../apps/control-plane/src/testing_agent/modules/assets/routers/function_tests.py)，本地参数校验只能说明请求格式。只有服务端能验证冲突时才展示影响数量。提交超时且无法查证结果时返回“结果未知”，不自动重发。执行测试可能影响外部环境，应把目标环境、授权范围和运行 ID 纳入验收。

验证范围仅为源码和本地契约检查。真实登录、项目隔离、模型调用效果与写入恢复均待实现后验证。
