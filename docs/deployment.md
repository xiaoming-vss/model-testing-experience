# 统一配置、部署与本地开发

以下命令均在仓库根目录执行。各应用的命令和专项检查见 [文档总索引](README.md)。

## 统一配置

管理脚本要求 Python 3.11+，本地运行 AI Worker 要求 Python 3.13（uv 根据各项目的版本文件管理解释器）。

```sh
python3 scripts/manage.py init
```

编辑 `config/platform.toml`。首次初始化会生成随机数据库密码、JWT 密钥、集成密钥和 Worker 令牌，重复执行不会覆盖。该文件以及生成的运行配置均被 Git 忽略。提交示例文件 `config/platform.example.toml`，不要提交实际配置。

已有部署接入独立集成 Worker 的配置准备：

```sh
python3 scripts/manage.py upgrade-config
```

该命令补齐专属令牌、共享运行代次、集成执行开关，以及系统超级管理员、登录限流和 JWT 有效期配置；保留已有密钥、自定义配置值及配置文件权限，重复执行保持文件原样。`init` 继续不修改已有文件。配置补齐不代表集成 Worker 拆分已经上线，`control_plane.integration_execution.enabled` 默认关闭。实施进度见[集成 Worker 实施记录](control-plane/integration-worker-implementation.md)。

AI 与 API/UI Worker 的领取证明、检查点及心跳能力默认关闭。生产启用开关、跨副本密钥环、遗留流量门禁和回滚顺序见 [ADR 0053](control-plane/adr/0053-worker-lease-proof-and-checkpoint-receipt.md)。

首次启动控制面前必须完成数据库迁移，并确认 `control_plane.security.super_admin.username`、`email` 已填写。控制面启动时要求数据库 DSN 非空；缺失会直接失败，DSN 由 `manage.py` 根据 `[database]` 或内置 MySQL 配置生成。JWT、集成密钥和 Worker 令牌必须至少 32 个字符，且不能使用 `change-me` 等占位值；不满足时控制面启动失败。`init`/`upgrade-config` 会为缺失、空值或 `initial_password = "GENERATE"` 生成随机值；运行时仍为空或占位值则拒绝创建超级管理员。生产环境应显式设置强密码或在首次登录时按强制改密流程修改。超级管理员丢失密码时使用运维 CLI，详见[认证、账号与系统管理员](control-plane/authentication.md)。

`shared` 统一定义服务地址、发布端口及认证密钥；`database.url` 指定已有数据库，留空时使用下方的内置数据库字段。`control_plane`、`ai_worker`、`api_ui_worker`、`integration_worker`、`perf_worker` 区块递归覆盖各项目示例配置中的同名字段。地址、令牌、监听端口和存储路径最终由管理脚本按运行模式统一设置。

默认只允许本机访问。服务器部署时将 `shared.bind_host` 改为 `0.0.0.0`，浏览器通过服务器 IP/域名和发布端口访问。当前编排提供 HTTP；域名 HTTPS 可由部署环境的反向代理提供。S3 Endpoint 必须能被浏览器和 Worker 访问，并为前端配置 CORS。

`redis.url` 留空时 Compose 启动内置 Redis，仅通过 `127.0.0.1:${REDIS_PORT}` 发布；填写 `redis://` 或 `rediss://` 地址时自动叠加 `deploy/compose.external-redis.yaml`，不启动本地 `redis` 服务，也不生成 `REDIS_PORT`。外部地址必须同时能被控制面和 api-ui-worker 访问。

## 环境区分

| 维度 | 开发/验证 | 生产 |
| --- | --- | --- |
| 部署方式 | 本机 Compose，`shared.bind_host = 127.0.0.1` | Kubernetes chart-per-service 或受控 Compose |
| namespace / 配置 | `mtx-dev`；`.runtime/k8s/*-values.yaml` | 独立 namespace；values 位于仓库外受控目录，由部署流水线生成 |
| 数据库 / Redis | 内置或共享测试实例 | 外部高可用 MySQL、外部 Redis；启用备份和最小权限账号 |
| S3 | 测试桶、测试前缀 | 生产桶、独立前缀、CORS、最小权限和备份策略 |
| 集成执行 | 默认关闭或单项目灰度 | 仅白名单项目启用，独立 Worker 令牌和运行代次 |
| 副本 / 资源 | 默认 1–2 副本，资源可留空 | 控制面多副本，Worker 按队列扩容，显式 requests/limits |
| 暴露 / 观测 | 本机端口或 NodePort HTTP | Ingress/内部负载均衡、TLS、集中日志和监控 |
| 备份 / 演练 | 可选 | 每日及变更前备份，至少季度恢复演练 |
| 发布门禁 | 根测试和 Compose 配置检查 | 按[发布检查清单](release-checklist.md)执行，记录镜像 digest |

开发环境可以使用简化配置；生产环境不得复用开发数据库、桶、Redis 或 Worker 令牌。K8s 的 namespace、values 覆盖和秘密处理见[环境与 values 覆盖](deployment-k8s.md#环境与-values-覆盖)。

## Kubernetes

平台提供 chart-per-service 的 Helm 部署方式，每个服务一个独立 chart 和独立 values，见 [Kubernetes 部署](deployment-k8s.md)。当前只覆盖平台本身，不包含性能 Worker；MySQL、Redis、S3 使用外部地址。

## Docker 整体启动

当前 Compose 项目名是 `mtx`。从旧 `testing-agent` 部署升级时，先阅读 [旧数据卷兼容说明](naming.md#已有-docker-部署的数据卷)，避免创建另一套空卷。

要求 Docker Engine 和支持健康检查依赖的 Docker Compose v2+。

```sh
python3 scripts/manage.py compose up -d --build
python3 scripts/manage.py compose ps
python3 scripts/manage.py compose logs -f
```

默认前端地址：http://127.0.0.1:8081 。控制面对外 19000（容器内 9000），MySQL 映射到 13306。

内置数据库模式先等待 MySQL，再由 migrate 初始化基线并检查测试数据结构。通过后依次启动控制面、前端和 Worker。数据库使用独立持久卷，业务文件使用私有 S3；AI 会话、日志及 Worker 临时产物仍使用运行目录或卷。控制面旧 storage 卷仅保留历史文件供恢复，不参与业务文件读取。第一次部署初始化空数据库，原备份目录中的数据库及运行数据不会自动导入。

### v1 数据库初始化

控制面只有一个基线迁移 `20261103_0001_v1_baseline`。在空库执行 `python3 scripts/manage.py migrate` 会应用基线，创建全部业务表和 `alembic_version`，并检查测试数据结构。第一版正式发布前，baseline 随模型变更直接更新，迁移链保持单一 revision；发布后冻结 baseline，之后的变更改为新增迁移。从旧 revision 升级仍按下文的一次性 stamp 条件处理。

数据库结构与模型的一致性由控制面测试验证；部署后如启动失败，先检查 `alembic_version` 是否为 `20261103_0001`，不要把已有旧库直接接到 v1 控制面。

### 已盖戳 MySQL 的测试数据结构同步

适用于已盖戳为 `20261103_0001` 的预发布库。`migrate --check` 只读检查全库结构，并专项核对新增版本表及主键、唯一约束和外键、集合条目的可空文件快照列和存储用途注释。旧库或部分同步时退出非零。`--sync-test-data` 在 MySQL 命名锁内只补齐这些结构，保留集合条目、文件记录、已有快照与 revision。异常列定义或冲突数据需停止并核查，修正后可重跑。其他历史版本的结构差异仍按原有运维流程处理。

1. 在维护窗口阻止新任务，等待 API 集合与 UI 调试、测试集等在途任务与回传结束。停止应用写入和 Worker 领取，并保存可恢复的数据库和对象存储备份。保留当前集成加密密钥以读取运行快照。先用目标库的隔离备份副本演练并比对结构、行数及代表性存量值。
2. 使用新控制面代码和指向目标 MySQL 的明确配置执行 `python3 scripts/manage.py migrate --check`、`python3 scripts/manage.py migrate --sync-test-data`、按[全库治理流程](control-plane/database-schema.md#数据库治理和恢复)核对并补齐调度和归档结构，再执行 `python3 scripts/manage.py migrate --check`。执行账号需有相关 schema 的 `CREATE`、`ALTER`、`INDEX`、`REFERENCES` 及读取权限。MySQL DDL 分步提交，中断时保持应用停写并重跑同步。已有库禁止用基线 downgrade。
3. 确认新版 API/UI Worker 已覆盖所有 UI 队列领取者，再恢复控制面和 Studio。以合成项目验证 S3 封存对象读取及三类运行，包括浏览器上传、下载和 UI 实时调试。已有数据库上的 Compose 外部库启动不会自动迁移，应先执行这组显式检查。

在应用容器内使用其控制面配置执行 `python -m testing_agent.db.schema --check` 和 `python -m testing_agent.db.schema --sync-test-data`。Compose 可用 `python3 scripts/manage.py compose run --rm migrate python -m testing_agent.db.schema --sync-test-data`。Helm 使用新控制面镜像的隔离维护 Job 执行同一命令，然后执行常规升级，迁移 hook 会复查结构。

### 本地已有库的一次性 stamp

本地开发库 `testing-agent-control-plane-b` 可以保留数据，但只允许做一次性 stamp，不执行 DDL。操作前先备份数据库，并在控制面目录确认：

```sh
uv run --locked python - <<'PY'
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from testing_agent.core.config import load_settings
from testing_agent.models import Base

url = load_settings().database_url.replace("mysql+asyncmy://", "mysql+pymysql://")
engine = sa.create_engine(url)
with engine.connect() as conn:
    context = MigrationContext.configure(conn, opts={"compare_type": True})
    assert compare_metadata(context, Base.metadata) == []
    print("metadata diff: 0")
engine.dispose()
PY
```

仓库已移除 0002–0005 等旧 revision。如果本地库的 `alembic_version` 仍指向旧 revision，直接执行 `alembic upgrade head` 会报找不到 revision，需要按本节 stamp 到当前基线，或重建空库后重新初始化。

确认 `compare_metadata` 为零差异、关键表行数与备份前一致后，执行：

```sh
cd apps/control-plane
uv run --locked alembic stamp --purge 20261103_0001
```

`--purge` 用于移除旧 revision 行后写入预发布阶段的唯一 baseline；stamp 只更新 `alembic_version`，不修改业务表。随后重新核对行数并访问 `/v1/health` 完成启动 smoke。该操作不适用于生产或任何需要升级的数据库。

AI 任务需要先配置平台中的模型服务及个人授权，并完成默认技能同步：本地使用 [默认技能同步命令](control-plane/skills.md)，Kubernetes 由 control-plane chart 的 `skillsSync` Job 自动完成。Worker 按任务／阶段拉取当前默认技能到任务独立目录，不再按项目手工预置技能。代码部署不等于默认技能源文件及业务数据迁移。

停止服务并保留数据：

如集成 Worker 仍有未回传结果，先按 [Worker 运维说明](integration-worker/README.md#停止与结果日志)停止并导出对应副本证据；down 后重新 up 不会自动挂回旧匿名运行卷。普通 Worker 维护可使用 stop/start 保留容器和运行卷。

```sh
python3 scripts/manage.py compose down
```

已有 MySQL 卷初始化后，修改统一配置中的数据库密码不会自动更改数据库内的账号密码，需要配合数据库账号管理操作。

内置 MySQL 默认启用慢查询日志，`database.slow_query_log = true`、`database.long_query_time = 0.5` 由管理脚本生成 Compose 配置。日志写入 MySQL 数据卷中的 `/var/lib/mysql/slow-queries.log`，不进入 Git。修改后运行 `python3 scripts/manage.py configure --mode docker`，在下次重建 MySQL 服务时生效。已有外部 MySQL 不受 Compose 参数控制，需要数据库管理员配置同等选项；MySQL 8.4 可使用 `SET PERSIST slow_query_log = ON`、`SET PERSIST long_query_time = 0.5`，阈值对新连接生效，旧连接需要重连。日志轮转后使用 `FLUSH SLOW LOGS` 重新打开文件。

## 单独构建和更新

```sh
# 构建单个项目
python3 scripts/manage.py compose build ai-worker
# 首次启动指定服务及其必要依赖
python3 scripts/manage.py compose up -d ai-worker
# 后端已运行时，只更新 AI Worker
python3 scripts/manage.py compose up -d --build --no-deps ai-worker
```

更改 `shared.worker_token` 后需要重启控制面、AI Worker 和 API/UI Worker；更改 `shared.integration_worker_token` 后需要重启控制面和 integration-worker；更改 `shared.perf_worker_token` 后需要重启控制面和 perf-worker。更改数据库结构后需要重新执行迁移。每个子目录仍可按自己的 README 单独构建镜像。

性能 Worker 已加入 Compose，使用独立 `shared.perf_worker_token`、生成配置和匿名 `/app/runtime` 卷。一个容器同时只执行一个 k6 任务；提高压测并发需要增加副本或部署到独立压测主机。K8s 见 [性能节点部署](deployment-k8s.md#perf-worker)。运行说明见 [性能 Worker](perf-worker/README.md)。

独立集成 Worker 的启动、扩容、排空和结果日志说明见 [integration-worker 运维](integration-worker/README.md)。执行开关默认关闭，启动该进程不会自动切换现有项目。

## 本地独立启动

先按项目安装依赖：五个 Python 项目在各自目录执行 `uv sync --locked`；前端执行 `npm ci`；API/UI Worker 另执行 `uv run --locked playwright install chromium`（Linux 首次安装可使用 `--with-deps`）。Python 开发测试按项目 README 安装开发依赖。

使用已有数据库时，按下一节填写 `database.url`，跳过内置 MySQL 启动。如果使用内置的空数据库，先执行：

```sh
python3 scripts/manage.py compose up -d mysql
python3 scripts/manage.py migrate
```

然后在不同终端分别执行所需服务：

```sh
python3 scripts/manage.py run control-plane
python3 scripts/manage.py run ai-worker
python3 scripts/manage.py run api-ui-worker
python3 scripts/manage.py run integration-worker
python3 scripts/manage.py run perf-worker
python3 scripts/manage.py run studio
```

前端本地开发使用 Vite 默认端口（通常 5173），`studio_port` 是 Docker 对外端口。各 Worker 可分别启动；轮询模式的 Worker 需要可用的控制面。性能 Worker 默认使用生成配置中的 `poll` 模式；本地单次排查可在独立配置中改为 `once` 并设置 `[once].snapshot_file`。

也可先生成配置，再进入各子项目用原命令启动：

```sh
python3 scripts/manage.py configure --mode local
```

本地模式写入各项目被忽略的运行配置和前端 `.env.local`。Docker 模式只写 `.runtime/docker/` 和 `.runtime/compose.env`，不覆盖本地模式文件。生成文件不要手工维护，下次生成会覆盖；修改统一主配置即可。单独复制某个子项目使用时，仍可从该项目的示例文件生成配置。

脚本不会修改已经设置的进程环境变量。AI Worker 原有 `TESTING_AGENT_*` 环境变量仍可覆盖 TOML；统一配置未生效时应检查终端或服务管理器中的旧变量。

## 连接已有 MySQL

在 `config/platform.toml` 的现有 `[database]` 区块填写 URL（不要重复添加区块）：

```toml
[database]
url = "mysql+asyncmy://用户名:密码@127.0.0.1:3306/数据库名?charset=utf8mb4"
```

非空 URL 在本地与 Docker 模式下均优先使用，此时 `database.name/user/password/root_password` 和 `shared.mysql_port` 不再用于连接。支持 `mysql+asyncmy://`，也会将 `mysql://` 自动转换。用户名、密码中的特殊字符需 URL 编码，例如 `@` 写为 `%40`、`#` 写为 `%23`、`%` 写为 `%25`。数据库地址独立于 `shared.local_host`，无需更改其他服务地址。

本地运行 `python3 scripts/manage.py run control-plane` 会自动生成并加载配置。也可以只执行 `python3 scripts/manage.py configure --mode local` 检查生成文件，然后按上一节分别启动服务。

Docker 下使用容器可访问的数据库地址；`127.0.0.1` 指向容器自身。连接宿主机 MySQL 可使用 `host.docker.internal`，编排已为控制面和迁移服务添加宿主机映射，MySQL 需允许来自容器网络的连接。远程数据库则填写对应主机地址。脚本不会自动改写 URL 的主机名。

设置 URL 后，`manage.py compose` 自动加载 `deploy/compose.external-db.yaml`（需要支持 `!reset` 的 Docker Compose）。普通 `compose up` 不启动内置 MySQL，也不自动执行数据库迁移；控制面使用已有表结构。若明确需要初始化一个空数据库，可手动运行：

```sh
# 本地
python3 scripts/manage.py migrate
# 或通过 Docker
python3 scripts/manage.py compose run --rm migrate
```

已有同 revision 的数据库按[测试数据结构同步](#已盖戳-mysql-的测试数据结构同步)准备，并核对其他历史结构差异。将 URL 留空可恢复内置数据库模式。

## 检查

根编排和 Compose 检查的命令、前置条件见[验证命令矩阵](commands.md#根目录与部署编排)。各子项目的完整检查入口也从该矩阵进入。

## 禅道连接器退出（2026-10-03）

平台已改为直接调用项目配置的禅道 MCP，默认编排不再启动 connector-zentao，管理脚本不再生成其配置或提供 run zentao。
旧 platform.toml 的 shared.zentao_port、zentao 区块可删除；未删除也不会启用连接器。已有业务数据、旧绑定和凭据不自动删除。

升级控制面和 Studio 后，通过 `python3 scripts/manage.py compose up -d --build --remove-orphans` 清理同一 Compose 项目中残留的旧连接器容器。
执行前确认使用原部署的 Compose 项目及数据卷配置；这条命令不删除数据卷。手动运行的旧连接器应在升级完成后停止。
connector-zentao 的源码、专属文档及独立启动入口已删除；平台仅保留 MCP 集成。

保留并单独运维 Zentao MCP Server 和禅道实例，不能把它们当作旧连接器停止。配置的 MCP 端点必须能被控制面所在环境访问；容器里的 127.0.0.1 指向容器自己。
用例推送的契约修正、异常结果和验收限制见 [用例 MCP 推送](control-plane/zentao-mcp-case-push.md)。

## ZenTao-MCP 手动部署模板

平台默认编排不启动 MCP。仓库的 `deploy/zentao-mcp/` 只保存 Compose、无凭据配置示例和启动入口，直接使用 `xiaoming-x/zentao-mcp:2026-10-04-attachments` 的已发布镜像（完整 digest 固定在 `deploy/zentao-mcp/compose.yaml`）。用户复制并编辑配置后，在独立部署目录执行 `docker compose pull` 和 `docker compose up -d`；不通过 `manage.py` 生成 MCP 配置，也不依赖平台 TOML。项目所有者填写各自可达的 MCP 地址，成员各自授权。配置、多容器、端口、网络与排障见 [完整指南](control-plane/zentao-mcp-deployment.md)。

## AI Agent 底座选择

`config/platform.toml` 的 `[ai_worker.agent] backend` 支持 `nanobot`（默认）和 `pi`。Compose 始终只有一个 `ai-worker` 服务和 `mtx/ai-worker:local` 镜像，后端只决定生成的 `worker.toml` 与运行时卷（`ai-runtime` / `ai-pi-runtime`）。切换前处理在途任务，再执行 `python3 scripts/manage.py compose up -d --build ai-worker`。安装、模型配置和会话边界见 [Pi 后端](ai-worker/pi-backend.md)。

从旧的 `ai-worker` / `ai-worker-pi` 双项目布局升级时：

1. 先执行 `python3 scripts/manage.py upgrade-config`，把旧的 `[ai_worker_pi.*]` 和 `[ai_worker.nanobot]` 迁移到 `[ai_worker.agent.*]`；已有统一配置优先，不会被旧值覆盖。
2. 再执行 `python3 scripts/manage.py configure --mode docker`。镜像名和运行时配置路径已统一为 `mtx/ai-worker:local` 与 `.runtime/docker/ai-worker.toml`，不重新生成会继续使用旧文件。
3. 旧的 `.runtime/docker/ai-worker-pi.toml` 不会自动删除，也不再被 Compose 挂载；确认新的 `ai-worker.toml` 已生成并可启动后，可手工清理该残留文件。运行时卷名未变（`ai-pi-runtime` / `ai-pi-logs`），已有会话数据不受影响，但会话历史不跨底座迁移。
