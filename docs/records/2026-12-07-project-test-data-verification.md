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

暂停提交并排空 API 集合、UI 调试和 UI 测试集，备份及停写后执行[数据库检查与同步](../deployment.md#已盖戳-mysql-的测试数据结构同步)，确认所有领取者均支持新版 UI 步骤，再恢复服务。已有库需要目标 MySQL 的 DDL 权限、可读的原运行加密材料，以及支持带 Range 的 GetObject 的对象存储。性能 Worker 文件线协议沿用原结构。隔离验收未触及已有业务库、现行服务或远端分支。

隔离空 MySQL 库通过升级、降到 base、再升级，并读回新表、唯一约束和快照列。实际部署存储与已有数据库结构同步仍需在目标环境验收。

## 仓库检查

| 入口 | 命令与结果 |
| --- | --- |
| 控制面 | `uv run --locked --extra dev python scripts/check.py` 通过 Ruff、mypy 和 1931 项全量测试，220 项跳过、3 项子测试通过。受影响的六个测试文件重跑通过 60 项。另用 `CONTROL_PLANE_TEST_DATABASE_URL` 指向一次性空 `_test` 库运行 `pytest -q tests/test_mysql_initialization.py`，50 项通过 |
| API/UI Worker | `uv run --locked --extra dev pytest -q` 通过 185 项。Ruff 与 mypy 通过 |
| 性能 Worker | `uv run --locked --extra dev pytest -q` 通过 126 项。实际 k6 写入隔离 Prometheus，按 `run_id` 可查 |
| Studio | Node 22.23.1 下 `VITEST_MAX_WORKERS=2 npm run verify` 通过全部检查和构建，227 个测试文件、1278 项测试通过。并行执行其他检查时的首次运行在三个未改动测试文件出现六处等待超时或找不到控件，限并发完整复跑通过。Vitest 输出一条 CSS 解析告警 |
| 仓库 | `python3 -m unittest discover -s tests -v` 通过，87 项中 4 项按条件跳过。`python3 scripts/manage.py compose config --quiet`、`helm lint deploy/helm/charts/control-plane`、`python3 scripts/check_docs.py` 和 `git diff --check` 通过 |

## 独立评审后的复验

以本机 `dev` 的 `d1ba26619b9c57c9e798371f77ba21bd12f06409` 基线 DDL 建立另一份 MySQL，基线盖戳后写入合成集合条目。新空库运行 `APP_CONF=<隔离配置> python -m testing_agent.db.schema`。旧库及部分同步库依次运行 `python -m testing_agent.db.schema --check`、`--sync-test-data` 两次、`--check`。初次检查和默认部署命令拒绝缺结构的同 revision 库，补齐之后 78 张表的规范化 `SHOW CREATE TABLE` 与空库一致。旧条目所有原字段不变，新增列为 SQL NULL。部分同步库的已有版本行和非空文件快照原值保留，缺失的唯一约束和外键补齐。整个流程保持原 revision。

| 评审项 | 隔离结果 |
| --- | --- |
| API 集合请求 | 暂停隔离 API/UI Worker，排队 multipart v1，再修改文本和文件排队 v2，随后把保存用例改成另一方法、路径和 JSON。恢复后两个实际请求各自发送排队时的 URL、方法、请求头、查询、文本和文件，报告与子运行历史一致。缺完整快照的旧条目整体读取现用例请求。新模板和初始变量保存在加密执行材料，模板函数及提取变量沿用 Worker 求值规则，项目报告按现有秘密遮蔽边界展示实际回传 |
| 性能异名版本 | 从真实编辑器选定 `orders-renamed.csv` v3，之前异名版本附加但未成为脚本引用的布局被修正。原 YAML 保留 `orders.csv`，k6 实际读取 v3 行。独立同名资产选择返回冲突提示，原关联和脚本不变 |
| 发布一致性 | RustFS 封存对象删除后发布返回 409，资产列表无新增。恢复合成对象后并发同文件发布获得相同版本。不同文件并发仍为连续版本。存储无法查询的回归注入连接异常，返回 503，上传仍处于可重试态且版本号未消耗 |
| UI 调试和历史 | 1280px 与 390px 通过原编辑器直接发起实时调试，严格控制面响应 200，Chromium 读取文件后完成。在真实编辑器把用例改绑 v2 并保存，原单用例执行日志与测试集历史明细仍显示 v1。新增的可选历史字段仅含步骤序号、文件名和版本号 |
| 权限、旧用例和窄屏 | 真实 API multipart、Chromium、k6 均读到 v1，改绑 API 后只该入口读到 v2。跨项目和无下载权被拒绝，旧无文件的 API/UI/性能执行通过。390px 搜索空态、键盘取消、上传 v1/v2 后下载原 v1 字节均通过 |

隔离复现使用 MySQL 8.4、RustFS 1.0.3、Google Chrome、k6 和回环接收端。脚本、浏览器截图和逐项日志存于 `/tmp/mtx-test-data-fix.OSaWhOf2/`。其中 `prepare_stamped.py` 校验旧库、部分库及空库，`live.py seed` 和 `live.py main` 建立并执行合成项目，`fix_probes.py mixed-api <隔离 API/UI Worker PID>`、`rename-run`、`orphan` 和 `ui-suite` 复跑独立问题，`browser.py 1280` 和 `browser.py 390` 验证编辑入口，`ui-history`、`ui-rebind`、`rename`、`version` 选择对应浏览器场景。脚本只适用于本次一次性实例，重新运行前需重建隔离服务并替换回环地址。目标环境的库备份副本、对象存储权限及网络中断恢复、滚动部署中的混合版本 Worker 仍待独立验收。

## 第二次复评后的验证

私有 multipart 文件解绑后转为到期清理候选。清理器先排除当前用例绑定，再检查单次运行的请求和集合条目的文件快照，持有文件行锁才决定是否领取清理。存在排队、持有租约或正在停止的依赖时，继续保留对象。每个任务到达终态后不再保留该任务的依赖，新发起的重试使用当前配置。API Worker 下载仍须匹配项目、租约、Worker、冻结文件元数据和原有 `attached` 状态。旧集合的空快照在首次交付时用锁定的已保存请求补齐。未新增数据库结构或修改 Worker 线协议。

| 场景 | 验证结果 |
| --- | --- |
| 私有文件保留 | 在隔离 MySQL/RustFS 暂停 API/UI Worker，排队集合、单次运行和实时发送，再换绑共享版本。恢复后实际接收端读到原私有文件字节，新集合读到共享文件字节。旧 NULL 集合读取当时绑定的私有文件并持久化交付快照 |
| 任务与清理 | 仍绑定的到期私有文件未被清理。解绑后，只要有一个可执行依赖，真实清理命令保留旧对象。取消的任务未执行，失败、停止、重复取件及最后依赖结束后的回收由定向用例覆盖。最后一次真实清理后读不到旧封存对象，元数据行也已移除 |
| 并发 | MySQL 初次同时删除用例和排队时发现二级索引与主记录锁顺序冲突。排队与旧 Worker 快照统一按用例业务唯一键加锁后，实际并发删除/排队连续五次通过，并有 MySQL 回归锁定该顺序。实际并发换绑/排队冻结了同一保存时点的输入 |
| UI 历史 | Chromium 实际执行单用例及测试集。禁用上传步骤不出现在历史投影，启用但因前置失败未执行的步骤可出现在“运行快照中的测试数据”，两个场景接收端均未收到文件。1280px 与 390px 的正式调试日志及测试集报告均通过浏览器检查 |

在控制面目录运行 `uv run --locked --extra dev python scripts/check.py --tests tests/test_api_case_files.py tests/test_test_data_versions.py tests/test_api_run_contracts.py tests/test_ui_run_snapshot.py tests/test_worker_contract.py tests/test_architecture_layers.py tests/test_stored_file_access.py tests/test_stored_files.py` 通过 Ruff、格式、mypy 与 149 项测试。`CONTROL_PLANE_STORAGE_LIVE=1` 和 `CONTROL_PLANE_TEST_DATABASE_URL` 指向一次性实例时，`pytest -q tests/test_storage_live.py tests/test_mysql_initialization.py` 通过 61 项。实测存储用例原先引用已删除的 `StoredFileService.metadata`，改用现行授权入口后，需求与 Bug 的下载权限断言均通过。Studio 在 Node 22.23.1 下执行 `VITEST_MAX_WORKERS=2 npm run verify`，227 个文件、1278 项通过，有既有 CSS 解析告警。文档和 Git 差异检查通过。

证据在 `/tmp/mtx-retention.kcRA2wce/`。`queue_retention.py <隔离 Worker PID>` 和 `delete_race.py <隔离 Worker PID>` 使用回环地址、合成记录及一次性桶，`ui_projection.py` 与 `projection_browser.py 1280` / `390` 验证两类历史投影。部署仍需按前述顺序排空旧任务、备份并校验前一版本要求的共享资产库结构及对象存储。此次验证仅用隔离实例，目标库备份、同步和目标桶复验由主话题负责。

## 旧集合重叠交付复验

在默认 MySQL `REPEATABLE READ` 中，一个真实 HTTP 快照请求完成条目发现后暂停。另一个请求先冻结并交付，编辑器随后换绑为共享文件。`bb0f9795` 的暂停请求恢复后读到旧的一致性视图，覆盖首个加密快照，随后原文件下载 404、替代文件下载 200。修复后仍按用例、任务的原锁顺序执行，加锁后对集合运行和条目做当前读并刷新会话中的对象，复用首个已冻结请求。

修复后两个 HTTP 请求同为 200，完整请求模板相同，已保存的加密材料逐字节相同。原私有文件下载 200 并返回原始字节，替代文件下载 404，其他 Worker 仍被拒绝。隔离执行再次覆盖新集合、单次和实时发送在换绑后读取原私有文件，新运行读取当前共享版本，以及清理在最后一个任务终态后回收旧文件。

可在隔离环境从控制面目录运行 `CONTROL_PLANE_STORAGE_LIVE=1 uv run --locked --extra dev pytest -q tests/test_storage_live.py -k overlapping_legacy`。该回归用真实 MySQL、RustFS 及两次 HTTP 调用固定交错。独立网络复现脚本 `legacy_replay_http.py`、测试应用 `probe_app.py`、修复前后日志和实际 Worker 回归位于 `/tmp/mtx-legacy-replay.lXHD7FPN/`。控制面静态及定向 119 项通过，真实存储与 MySQL 验证 62 项通过。无新增结构或隔离级别变更，目标数据库和服务保持原状。

## API 环境删除与快照的锁顺序复验

MySQL 8.4.11 默认 `REPEATABLE READ` 下，`8e260832` 的快照先锁任务再等集合运行，环境删除先锁集合运行再等任务。固定交错得到 GET 200、DELETE 500，InnoDB 记录 DELETE 被回滚。修复后，API 环境、用例和集合删除在锁住父资源后发现关联任务，取得任务锁后才删除运行或条目。集合排队与写入用例结果所需的父记录锁先于任务，完成回传在锁任务后读取结果状态。集合快照继续先锁用例和任务，再当前读运行和条目。

| 隔离 HTTP 交错 | 结果 |
| --- | --- |
| 快照先持任务锁，环境删除等待任务 | GET 200、DELETE 200，后续快照 404 |
| 环境删除先持任务锁，快照等待任务 | DELETE 200、GET 404 |
| 带提取变量的条目完成与环境删除 | 完成 200、DELETE 200，环境变量及子运行均随删除清理 |
| 重叠条目完成、取消与环境删除、快照与用例删除 | 各请求均返回 200，两次条目完成只产生一个子运行 |
| 用例删除与排队 | 五次并发请求成功，无已删用例的运行依赖，原私有对象清理成功 |
| 旧 NULL 快照重放和实际 Worker | 两次 GET 200，交付相同请求，首个加密快照保持原值。原私有文件下载 200 且字节相等，替代文件 404，其他 Worker 403，缺 Worker 令牌 401。新旧集合、单次及实时发送和最后一个活动依赖结束后的回收通过 |

在控制面目录，用指向一次性 MySQL 和 RustFS 的 `APP_CONF` 运行 `CONTROL_PLANE_STORAGE_LIVE=1 uv run --locked --extra dev pytest -q tests/test_storage_live.py -k environment_deletion`。测试在删除请求身份认证后提交新运行，以真实 MySQL 锁等待验证任务和运行的顺序。测试账户需能读取 `performance_schema.data_locks` 与 `data_lock_waits`。Ruff、格式、mypy 与 136 项定向测试通过，真实 MySQL/RustFS 套件 63 项通过。同一项锁等待回归以旧源码运行得到 GET 200、DELETE 500。回环网络交错脚本和独立日志在 `/tmp/mtx-lock-order.cKXLiIjZ/`。此修复无数据库结构或 Worker 协议变更，目标环境仍按[原部署流程](../deployment.md#已盖戳-mysql-的测试数据结构同步)核验。
