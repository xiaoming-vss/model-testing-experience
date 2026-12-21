# Kubernetes 部署

六个服务各自维护一份可单独安装、升级和打包的 [Helm Chart](../deploy/helm/charts)。从 0.2.0 起，K8s 直接使用 Chart 内置配置和目标命名空间的 Secret。部署机只需 Helm 和 kubectl，无需运行 manage.py、生成 values 或复制本地 TOML。

## 前置条件

- Kubernetes 1.30+、Helm 3.16+、同一命名空间和可供 Worker 使用的 RWO StorageClass。
- 六个镜像已推送，架构匹配节点。默认仓库为 `crpi-dkip02fuesikq3zy.cn-hangzhou.personal.cr.aliyuncs.com/xiaoming-x/<服务名>`，示例 tag 为 `v1.0.0`，请核对实际发布版本。
- 外部 MySQL 数据库及迁移权限。已有库先备份并核对[测试数据结构](deployment.md#已盖戳-mysql-的测试数据结构同步)。安装会执行迁移。
- Redis 可留空，实时通知降级为轮询。默认技能、文件和产物需要启用 S3，准备可由浏览器和 Worker 访问的端点、桶和 CORS。

## 配置事实源与一致性策略

2026-11-19 的 K8s 与本地 values 逐字段比较方案已于 2026-12-17 废弃，见 [ADR 0083](control-plane/adr/0083-kubernetes-chart-configuration.md)。本地与 Compose 继续使用 platform.toml。修改应用配置时同步维护对应 Chart 和[渲染测试](commands.md#根目录与部署编排)。

| 服务 | 工作负载 | 配置入口 | 使用的运行 Secret 键 |
| --- | --- | --- | --- |
| control-plane | Deployment、可选调度器、迁移和技能 Job | /app/config/local.toml | 下表全部适用键 |
| studio | Deployment | ConfigMap 的 API_UPSTREAM | 无 |
| ai-worker | StatefulSet | /app/config/worker.toml | WORKER_TOKEN |
| api-ui-worker | Deployment | /app/config.toml | WORKER_TOKEN、REDIS_URL |
| integration-worker | Deployment | /app/config/local.toml | INTEGRATION_WORKER_TOKEN |
| perf-worker | StatefulSet | /app/config/local.toml | PERF_WORKER_TOKEN |

五个后端通过 Chart 内置的 TOML 模板创建 ConfigMap。Pod 的 `init-config` 使用同一个应用镜像，按键通过 `secretKeyRef` 读取凭据，转义并校验 TOML 后写到内存卷，文件权限为 0600。应用只读挂载最终文件。控制面迁移使用单独的 pre-install/pre-upgrade ConfigMap，先于迁移 Job 创建。普通配置变更通过 checksum 自动滚动。

## 准备 Secret

先创建命名空间。在其中准备镜像拉取 Secret `aliyun-registry` 和运行 Secret `mtx-runtime`。已有命名空间可跳过创建步骤。私有仓库认证文件应只含目标仓库的可用登录凭据。

```sh
kubectl create namespace mtx-dev
kubectl -n mtx-dev create secret generic aliyun-registry \
  --type=kubernetes.io/dockerconfigjson \
  --from-file=.dockerconfigjson=/secure/mtx/registry.json
```

运行 Secret 类型为 Opaque。每个键的值都是原始字符串，勿附加引号、TOML 字段名或换行。可由秘密管理系统提供，或在受控目录为每个键准备一个同名文件。

| 键 | 值 |
| --- | --- |
| DATABASE_DSN | 完整的 `mysql+asyncmy://用户:密码@主机:3306/数据库?charset=utf8mb4`，特殊字符按 URL 编码 |
| REDIS_URL | 完整 redis:// 或 rediss:// 地址；不用时保留此键，值为空 |
| ADMIN_PASSWORD | 初始管理员强密码，至少 8 个字符，不能使用占位值 |
| JWT_KEY、INTEGRATION_KEY | 两个独立随机密钥，各至少 32 个字符 |
| WORKER_TOKEN、INTEGRATION_WORKER_TOKEN、PERF_WORKER_TOKEN | 三个独立令牌，各至少 32 个字符；即使暂不安装某个 Worker，控制面也需要这三个键 |
| S3_ACCESS_KEY、S3_SECRET_KEY | 仅启用 S3 时需要 |

```sh
# 此目录只放上表的键文件，不放镜像认证文件。
kubectl -n mtx-dev create secret generic mtx-runtime --from-file=/secure/mtx/runtime/
kubectl -n mtx-dev describe secret mtx-runtime
```

如需按服务拆分 Secret，分别修改各自的 `existingSecret`，保持共享键值一致。不要将凭据传给 Helm，也不要在普通 URL 中嵌入密码。限制 Secret、Pod 与 Helm 发布记录的读取权限。领取证明功能另用 `config.worker_protocol.verification_secret` 的 `verification-keys.json`，非空 signing_kid 必须保留对应密钥环，详见 [ADR 0053](control-plane/adr/0053-worker-lease-proof-and-checkpoint-receipt.md)。

## 环境与 values 覆盖

在各 Chart 的 values.yaml 维护常用参数。也可通过 `-f` 传入仅包含环境差异的非敏感文件。镜像和拉取凭据由 `image.registry`、`image.repository`、`image.tag`、`imagePullSecrets` 控制。公开仓库可将后者设为空列表。生产应核对镜像 digest、配置资源限制并提供 HTTPS 入口。

- 控制面使用 `config.security.super_admin.username` 和 `email` 初始化管理员。Agent 授权需要 `config.agent_origin`，只填 HTTPS 源，不带路径和尾斜杠。数据库连接池的等待和回收时间位于 `config.data.db.user`。性能报告仅允许读取 `config.perf_reports.trusted_write_urls` 指定的受信监控地址。
- 开启对象存储时设置 `config.storage.s3.enabled`、endpoint、region、bucket 和 prefix。启用集成执行前配置 `config.integration_execution.runtime_generation` 和项目范围。
- Studio 和 Worker 默认访问 `http://control-plane:9000`。修改控制面 Service 端口时同步调整各服务的上游地址。
- AI Worker 通过 `config.agent.backend` 选择 nanobot 或 pi，通过 `config.worker` 调整并发。浏览器探索时间、最大状态数、证书校验和可执行路径见 `config.ui_generation`。默认校验证书。
- API/UI Worker 按负载调整 `shmSizeLimit`、`artifactsSizeLimit` 和跟踪开关。集成 Worker 共享单个 RWO 卷，保持一个副本。

### perf-worker

固定 poll 模式、自动节点身份、镜像内 k6 版本和 /app/runtime 路径。通过 `config.runner` 调整执行预算，`storage.storageClass` 指定存储，`nodeSelector` 可隔离压测节点。缩容或重启前排空任务、确认结果已回传并保留 PVC。不再需要包含 local.toml 的专用 Secret。

## 安装

先核对当前集群和数据库。以下命令从仓库根目录运行，使用各 Chart 的 values.yaml。若使用单独的覆盖文件，lint、template 和安装时应传相同的 `-f`。

```sh
kubectl config current-context
(
  set -e
  for chart in deploy/helm/charts/*; do
    helm lint "$chart"
    helm template "$(basename "$chart")" "$chart" -n mtx-dev >/dev/null
  done
  for service in control-plane studio ai-worker api-ui-worker integration-worker perf-worker; do
    helm upgrade --install "$service" "deploy/helm/charts/$service" \
      -n mtx-dev --reset-values --wait --timeout 15m
  done
)
helm list -n mtx-dev
kubectl get pods,svc,pvc,jobs -n mtx-dev
```

控制面先执行迁移，再创建服务。启用 S3 和 skillsSync 时，安装后 Hook 同步内置技能。失败时查看对应 Job 日志，修复后重新升级。安装完成后登录 Studio，检查技能、文件上传下载和各类任务领取与回传。

## 升级和回滚

从 0.1.x 升级时先迁移凭据、备份数据库，再从新 values 对照迁入需要的普通配置。旧版 .runtime/k8s 文件和 `--reuse-values` 可能携带明文凭据，禁止继续使用。旧 Helm 历史和 ConfigMap 可能留有凭据，应按发布策略限制访问并轮换。升级单个服务时使用上面的安装命令并指定该服务。

更新同名 Secret 的内容后，先排空在途任务，再执行以下操作。仅变更部分键时可只重启消费方。轮换共享令牌时协调控制面和 Worker，避免认证中断。

```sh
kubectl -n mtx-dev rollout restart deployment/control-plane deployment/api-ui-worker deployment/integration-worker
kubectl -n mtx-dev rollout restart statefulset/ai-worker statefulset/perf-worker
# 若启用了独立调度器，还要重启 deployment/control-plane-scheduler。
```

回滚前核对 Secret、应用与数据库兼容性。使用 `helm history` 确认版本后执行 `helm rollback <服务名> <修订号> -n mtx-dev`。Helm 不回滚外部 Secret 或数据库，必要时按[发布检查清单](release-checklist.md)恢复。

## 访问

```sh
kubectl get service studio -n mtx-dev
```

默认 NodePort：

```text
http://<node-ip>:30080
```

control-plane 只创建 ClusterIP Service，不对外暴露；Studio 通过 `API_UPSTREAM=http://control-plane:9000` 反向代理 `/v1/`。

## 探针

| 服务 | 探针 | 说明 |
| --- | --- | --- |
| control-plane | 无 | chart 不配置探针，避免 kubelet 持续轮询 `/v1/health` 刷日志；端点仍保留，可手工探测 |
| studio | `GET /healthz` | nginx 静态健康响应 |
| ai-worker | `GET /healthz:8080` | 进程级健康；端口由 `TESTING_AGENT_HEALTH_PORT` 控制，未设置时不启动（本地开发） |
| api-ui-worker | `GET /healthz:8080` | 进程级健康；端口由 `TEST_WORKER_HEALTH_PORT` 控制，未设置时不启动（本地开发） |
| perf-worker | readiness exec `--healthcheck` | 每 15 秒检查本地进度文件 |
| integration-worker | exec `--healthcheck` | 读取 `/app/runtime/health.json`，检查进程和进度年龄 |

## 存储

| 服务 | 路径 | 类型 |
| --- | --- | --- |
| ai-worker | `/data/runtime` | StatefulSet `volumeClaimTemplates`，每副本 RWO PVC |
| ai-worker | `/app/logs` | StatefulSet `volumeClaimTemplates`，每副本 RWO PVC |
| api-ui-worker | `/app/artifacts` | emptyDir + `sizeLimit` |
| api-ui-worker | `/dev/shm` | emptyDir，`medium: Memory`，默认 1Gi |
| integration-worker | `/app/runtime` | 单块 RWO PVC，Deployment `strategy: Recreate` |
| control-plane | `/tmp` | emptyDir |
| perf-worker | 运行数据 | 每个副本独享 RWO PVC |
| 后端服务 | 配置 | 内存卷只读挂载；Studio 使用 ConfigMap 注入 `API_UPSTREAM` |

PVC 的 `storageClassName` 为空时使用集群默认 StorageClass。

## 安全上下文

- control-plane：chart 不设置 `podSecurityContext` / `securityContext`；镜像自身以 UID 10001 非 root 运行。ConfigMap 以 `0444` 挂载，保证非 root 进程能读取配置文件；不挂载 ServiceAccount token。
- ai-worker、integration-worker：UID 10001、`runAsNonRoot`、drop ALL、`seccompProfile: RuntimeDefault`、`readOnlyRootFilesystem: true`、不挂载 ServiceAccount token。
- api-ui-worker：Playwright 官方镜像默认 root；`runAsUser: 0`、`allowPrivilegeEscalation: false`、`seccompProfile: RuntimeDefault`。如果 Chromium 在 `RuntimeDefault` 下无法启动，只对该 Pod 把 `securityContext.seccompProfile.type` 改为 `Unconfined`，不要全局放开。
- studio：官方 nginx 镜像默认 root；不启用 PSA/NetworkPolicy，仅保证无 privileged/hostPath。
- 首期不启用 PSA 和 NetworkPolicy；生产收紧时再按 namespace 标签和 CNI 能力补齐。

## 已知限制

- control-plane `/v1/health` 不检查 MySQL；数据库故障时 Pod 仍 Ready。
- ai-worker 收到 SIGTERM 会立即退出，滚动更新会中断在途任务；依赖控制面租约/重试。
- ai-worker `/data/runtime/workspaces` 只在启动时清扫过期失败工作区；运行期间无定期清理，PVC 会随异常任务累积；后续可加 CronJob。
- Studio 和 api-ui-worker 以 root 运行；首期无 PSA/NetworkPolicy。
- 无 Ingress/TLS；Studio 通过 NodePort 暴露。
- 无 Prometheus/Loki 接入；日志走 stdout，ai-worker 本地日志在 PVC。
- S3 endpoint 必须浏览器可达，否则预签名上传/下载失败。

## 排障

**Pod 起不来，日志提示配置缺失**

检查 Pod 事件、ConfigMap 和 Secret 键名。通过 `kubectl logs -n mtx-dev <Pod名> -c init-config` 查看初始化错误。

**控制面 CrashLoopBackOff**

先确认 migrate Job 成功、`alembic_version` 正确、`security.super_admin.username/email` 已填写且 `ADMIN_PASSWORD` 不是占位值；控制面启动时会 seed 超级管理员。

**Studio 502**

检查 `studio` ConfigMap 的 `API_UPSTREAM` 是否为 `http://control-plane:9000`，以及 control-plane Service/Endpoints 是否正常。

**Playwright 启动失败**

先确认 `/dev/shm` 已挂 1Gi；再检查 seccomp。只对 api-ui-worker 单独放宽，不要影响其他服务。

**PVC Pending**

检查 `persistence.storageClass` 是否存在、是否支持 RWO；ai-worker 每个副本会各创建 runtime/logs 两块 PVC。

## 独立调度与链路追踪

控制面 chart 默认 `scheduler.enabled=false`，保持原合并模式。开启后原 Deployment 使用 `--role api`，另一个 Deployment 使用 `--role scheduler`，`scheduler.replicaCount` 默认 2，最少 1。两者复用配置和密钥，Service 只选择 API。调度进程需连接同一个 MySQL 主库，选主连接独占。观察调度日志和过期任务恢复，再确认旧合并进程已退出。切换或回滚时注意短暂重叠。可填 `tracing.endpoint` 指向受信任的 OTLP HTTP 接收端完整路径，禁止在地址中放凭据。
