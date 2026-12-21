# ADR 0083 Kubernetes 独立 Chart 与凭据隔离

- 状态：已接受
- 日期：2026-12-17
- 消费方：控制面、Studio、AI、API/UI、集成和性能 Worker、发布流水线
- 取代：2026-11-19 Kubernetes values 与本地平台配置逐字段校验的部署约定
- 被取代：—
- 关联：[部署指南](../../deployment-k8s.md)

六个 Chart 独立发布。Kubernetes 以 Chart 内模板、非敏感 values 和目标命名空间的既有 Secret 为准。固定容器路径和运行约定留在模板中。Compose 和本地部署继续使用 platform.toml 与 manage.py。测试比对应用配置字段以发现遗漏，不要求不同环境使用同一数据库或凭据。

Studio 从 ConfigMap 取代理地址。五个后端和控制面 Hook 复用各自镜像初始化配置，仅向初始化容器注入所需 Secret 键，完整 TOML 存在内存卷内。领取证明密钥环沿用独立 Secret 和应用原生环境变量。Secret 内容不经过 Helm，轮换时必须重建对应 Pod。

升级到 0.2.0 时按[部署指南](../../deployment-k8s.md)重新提供非敏感覆盖项，禁用旧 values 复用。历史 Helm release 可能含旧凭据，需限制读取并轮换凭据。
