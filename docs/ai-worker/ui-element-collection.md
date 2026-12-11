# UI 元素盘点与 DOM 核验

UI 用例生成首阶段使用控制面冻结的正式功能用例和前端仓库 commit。AI Worker 从源码盘点登录页、页面、容器、控件和交互。快照有 `uiSurfaceMaterial` 时，Worker 还会用浏览器逐项核验，并补采源码无法静态确定的运行时元素。两条路径均通过阶段候选机制回传盘点结果。Worker 在下载 Skill 和准备仓库前检查 `uiWorkflowVersion`、`checkpointEnabled` 和 `currentStage`。 [控制面阶段协议](../control-plane/ui-three-stage-generation.md)

功能用例只圈定检查范围，不把每个需求目标匹配到具体控件。需求目标与元素的绑定、命名和参数化属于后续元素库阶段，不在本阶段猜测。

## 运行配置

浏览器不校验来源白名单，会话锁定在调用方本次提交的测试环境 URL 同源范围内。`[ai_worker.ui_generation]` 提供 `browser_exploration_seconds`（默认 900 秒）、`browser_max_states`（默认 12）、`browser_ignore_https_errors`（默认关闭，仅用于自签名证书的内部测试环境）和 `browser_executable_path`；修改 `config/platform.toml` 后使用 `scripts/manage.py` 生成运行配置。开启 `browser_ignore_https_errors` 后不再校验证书，登录凭据可能暴露给中间人，只在可信网络中使用。

AI Worker 镜像构建时按锁定的 Playwright MCP 版本安装对应 Chromium（`chromium-1255`），不使用系统浏览器版本。本地使用现有 Chrome 时，可将 `browser_executable_path` 指向浏览器路径，并在 AI Worker 项目目录运行 `npm ci`。本地使用 Playwright 随包浏览器时，必须用项目内锁定的 CLI 安装，不能使用全局或另一项目的 `npx playwright`：`node node_modules/playwright/cli.js install --with-deps chromium`。浏览器路径应对 Worker 运行用户可读和执行。

## Skills

- `mtx-extract-ui-test-surface`：源码盘点。读取 `sourceRoot` 和 `functionalCases`，交付 `ui_test_surface/1.0`，包含登录页、页面、容器、控件、反馈、交互、未知项和检查覆盖；每个元素带源码文件和行号。
- `mtx-verify-ui-surface`：DOM 核验与补采。按源码 `pages`、`containers` 和 `interactions` 到达页面或弹窗，核验源码控件并补采源码未覆盖的运行时元素；定义核验状态和 `runtimeVerification` 契约。

源码盘点下载 `mtx-extract-ui-test-surface`，带材料的快照额外下载 `mtx-verify-ui-surface`。Worker 从任务工作区的 `skills/<name>` 读取 Skill 和提示词，并负责源码准备、浏览器会话、确定性核验和平台发布。登录和导航属于盘点内容。

## 源码盘点

源码阶段沿路由、菜单和交互链读取页面及其子组件，记录：

- 登录页、登录表单和登录后的稳定入口；
- 菜单、页签、行操作等进入目标页面的控件；
- 表单字段、按钮、表格列、弹窗、只读文本和反馈；
- 精确渲染文案、i18n、显示条件、权限条件和源码 `file:line`；
- 控件到页面/容器的 `interactions`。

不读取需求正文或需求理解版本；正式用例只提供页面和流程范围。源码候选的定位是推断，`confirmed` 保持 `false`，由 DOM 阶段确认。

## DOM 核验

同一次尝试共用一个隔离浏览器。Worker 通过 stdio 调用 Playwright MCP，按源码页面/容器逐个到达；优先使用源码交互链，登录说明从当前租约的独立接口读取。浏览器访问范围限定在本次提交的测试环境同源，其他来源的请求会被中止；页面 POST 请求仅在填写并提交登录的短时间内放行。

到达后核验源码控件：

- 是否存在、可见、可访问名称和命中数量；
- 定位候选是否唯一命中；
- 源码有、运行时没有的控件保留并标记 `missing`，不删除。

每个源码控件增加 `verification.status`：

| 状态 | 含义 |
| --- | --- |
| `confirmed` | 运行时唯一命中 |
| `ambiguous` | 定位命中多个元素 |
| `missing` | 源码候选在运行时均未命中 |
| `not_checked` | 未到达、超过预算或源码没有定位候选 |

运行时唯一命中的定位追加到该控件的 `locatorCandidates`，使用 `evidenceType: "runtime"`、`confirmed: true` 和 `runtimeEvidenceRef`。

只补采源码没有覆盖、运行时真实存在且可定位的控件。无名称且无定位的容器、整段弹窗文本和图标按钮不进入补充清单；有稳定定位的运行时控件保留在 `runtimeVerification.controls`。源码有、运行时缺失的数量和每个 scope 的到达情况写入 `runtimeVerification.scopes`。

一次尝试内全部 scope 共用 `browser_exploration_seconds`（默认 900 秒）的预算，并最多访问 `browser_max_states`（默认 12）个页面/容器；超时或超限时保留已完成结果，其余标记为 `not_checked` 并写明原因。浏览器不可用时仍发布源码盘点，不因 DOM 核验失败丢弃静态结果。

测试环境 URL 和登录说明从当前租约的独立接口读取。登录说明是一段自由文本，写明账号、密码和额外验证信息；它随每轮浏览器决策交给模型，由模型按说明决定填写哪些文本控件，不限定两个字段。页面观察、验证证据和日志中出现登录说明原文或已填值时仍替换为脱敏标记。

首阶段产物不写入元素库，也不做命名归一、目标绑定或动态参数模板。历史 `ui_element_checklist/1.0` 候选继续可读；新首阶段只生成 `ui_test_surface/1.0`。
