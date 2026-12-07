# 项目测试数据版本化验收

- 日期：2026-12-07
- 状态：子分支实施，待独立评审
- 负责人：platform maintainers
- 来源：事项 30 通过的测试数据交互方案
- 关联：[测试数据版本 ADR](../control-plane/adr/0050-project-test-data-versions.md)、[文件存储](../control-plane/file-storage.md)

## 正式入口

- 资产库 → 测试数据。按项目搜索、发布新文件及新版、下载指定版本、查看当前引用来源。
- API 用例 → 请求体 → multipart → 文件字段。使用已有用例保存和发送入口，新引用与原私有上传共存。
- UI 用例 → 步骤配置 → `upload_file · 上传文件`。定位文件输入框并通过共享选择器绑定版本。单用例调试和测试集均通过实际 Chromium 注入文件内容。
- 性能用例 → 数据文件。选择项目版本后沿用原数据关联和脚本配置。CSV/JSON 及安全文件名规则保持有效；同名选择替换用例中的关联，脚本的数据来源仍按文件名配置。

## 隔离验收

用一次性 MySQL 8.4 初始化 Alembic 单一基线，通过真实 RustFS 私有桶上传、核验和下载。API/UI Worker、性能 Worker、Chrome/Chromium、k6 2.3.0 与 Prometheus 均指向独立回环地址上的合成项目。

| 场景 | 实际结果 |
| --- | --- |
| 上传 v1，三个入口关联 | 真实 API multipart 接收端、Chromium 文件输入框、k6 CSV 读取目标均收到 v1。三个运行保存 v1 元数据 |
| 上传 v2，主动切换 API | v2 发布后当前三处仍为 v1。确认改绑后 API 发送 v2，UI、性能及原 API 历史仍为 v1 |
| 集合路径 | API 集合和 UI 测试集真实运行成功。回归覆盖 API 集合先排队、后改绑、Worker 仍读取旧版本 |
| 发布失败与重试 | 未完成核验的上传发布返回 409。RustFS 错摘要无法发布，纠正后可完成核验。同一文件并发重试仅发布一次，不同文件并发发布分别分得 v2、v3 |
| 项目边界与旧数据 | 跨项目详情与未授权下载被拒绝。无共享引用的旧 API、UI 和性能配置真实运行成功。控制面回归覆盖三种编辑接口拒绝跨项目文件 |
| Studio 桌面与窄屏 | 1280px 在三个正式编辑器验证选择器。390px 验证资产详情、搜索无结果、API 选择器取消和新版上传。浏览器下载 v1 后核对原始字节。另以 22 个合成文件在深色 390px 检查列表和选择器分页及搜索回到首页 |

UI Worker 实际浏览器成功执行后，原完成回报会把 `currentUrl`、`suiteId` 或 `itemId` 发送给严格的任务事件接口，导致 HTTP 400。此次调整了 UI 结果的传输字段，后续单用例和测试集均完成入账。

## 响应字段兼容核对

资产端点由控制面响应模型统一转换 camelCase，分页 `total` 统计整个匹配结果。Studio 对没有 `testDataVersion` 的旧私有文件沿用原展示。API Worker 在 multipart 元数据中保留可选版本号，UI Worker 仅对 `upload_file` 读取测试数据绑定。性能 Worker 接收原有文件传输字段，版本号用于控制面与 Studio 的历史展示。旧导入文件、无文件步骤、旧历史快照沿用原有字段及缺省处理。

## 上线边界

先替换消费 UI 队列的 API/UI Worker，再部署控制面和 Studio。性能 Worker 文件线协议沿用原结构。预发布基线新增版本表及测试集条目快照列。空库可直接执行 `alembic upgrade head`。同版本号的已有库需要审定结构差异并同步，或按既有预发布流程重建可丢弃库。隔离验收未触及已有业务库、现行服务或远端分支。

隔离空 MySQL 库通过升级、降到 base、再升级，并读回新表、唯一约束和快照列。实际部署存储与已有数据库结构同步仍需在目标环境验收。

## 仓库检查

| 入口 | 命令与结果 |
| --- | --- |
| 控制面 | `uv run --locked --extra dev python scripts/check.py` 通过 Ruff、mypy 和全量测试。1929 项通过、218 项跳过、3 项子测试通过。跳过项包含未启用的外部测试层 |
| API/UI Worker | `uv run --locked --extra dev pytest -q` 通过 185 项。Ruff 与 mypy 通过 |
| 性能 Worker | `uv run --locked --extra dev pytest -q` 通过 126 项。实际 k6 写入隔离 Prometheus，按 `run_id` 可查 |
| Studio | Node 22.23.1 下 `npm run verify` 通过全部检查和构建，227 个测试文件、1278 项测试通过。分页调整后重跑类型、lint、Tailwind、构建与包体积检查，均通过。Vitest 输出一条 CSS 解析告警 |
| 仓库 | `python3 scripts/check_docs.py` 与 `git diff --check` 通过 |
