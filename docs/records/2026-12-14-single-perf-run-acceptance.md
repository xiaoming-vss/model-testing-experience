# 单用例报告实施与验收

- 日期：2026-12-14
- 状态：开发环境联调记录
- 负责人：平台维护团队
- 来源：隔离 MySQL、Prometheus、私有 S3、真实 k6 和 Studio 构建产物验证
- 关联：[ADR 0065](../control-plane/adr/0065-single-perf-run-report.md)、[设计评审稿](2026-12-14-single-perf-run-report.md)、[只读核对](2026-12-14-single-perf-run-metrics-validation.md)、[实施说明](../control-plane/perf-report.md)

## 服务链路

测试库使用随机名称，在空 MySQL 中执行唯一基线。通过 FastAPI TestClient 创建账号、项目、回环性能环境、监控接入和手动运行，调用 Worker 领取、冻结快照、开始及完成接口。使用实际 Perf Worker 编译器和 k6 2.3.0 执行该快照。目标为临时本机 HTTP 服务，仅访问 /stock 和 /order，分别返回 200 和 503。Prometheus 3.13.5 使用独立容器开启接收，S3 使用本机私有桶的随机测试前缀。验证后清除该前缀、容器与临时数据库。

1. 1 VU 跑 8 秒，运行中累计接口与趋势接口均查到 93 次请求、46 次失败。两个步骤结束时各执行 127 次，确认库存失败率为 0，创建订单失败率为 100%。监控请求总数 254，HTTP 失败数 127。
2. 验收条件 http_req_failed 的 rate 小于 0.01，实际为 0.5。k6 退出码 99，执行完成且阈值未达标。业务失败步骤归因为 request。
3. 首轮发现按 MySQL 秒级时间截取时仅收到 219 次请求。改为优先使用 result_json 的原始 Worker 起止时间后，两轮重新验收均得到 254 次。末轮结束时刻为 UTC 14:45:25.741882，MySQL DATETIME 为 14:45:26，报告保留原时间精度。
4. 触发控制面后台归档单轮，状态变为 ready，重新请求同样区间和两个接口返回 archive，21 条序列与归档前逐点相同。此处直接运行归档任务函数，未用浏览器触发生成。
5. 工作台历史与控制台链接在 Studio 测试中验证。Chromium 使用上述响应离线加载正式构建，在 1440×1020 下验证单接口选择、拖选后同时提交 stepId 和 UTC 起止时间、恢复全程保留接口条件，页面无水平溢出。未进行实际用户账号下的浏览器登录联调。

## 接口兼容与限制

- 新增报告、时序 GET。原 Worker 事件字段、运行快照及导入格式不变，新增子指标保留在既有 metrics 内。旧运行不自动补档，旧摘要缺项为空。Suite 继续使用原有弹窗。
- 相对设计稿，报告复用已有详情接口，时间序列采用毫秒时间戳，清单直接存入数据库，手动运行在创建时预登记归档任务。归档保留可用源样点，查询时限制点数。归档与在线读取均有容量限制。
- 验证覆盖本机无认证接入。未实测独立网关、生产认证、大规模并行查询和长周期存储。单次成功不代表全部环境的性能保证。

## 验证命令与结果

- 根目录 `python3 -m unittest discover -s tests -v` 共 93 项，跳过 4 项，其余通过。`python3 scripts/manage.py compose config --quiet` 通过。文档检查 `python3 scripts/check_docs.py` 仍报已有 ADR 0060、0061、0063、0064 的 11 个元数据缺项。新增文档的本地链接核验通过。
- Perf Worker 按命令矩阵执行 Ruff、格式、mypy 和 `uv run --locked --extra dev python -m pytest -q`，133 项通过。
- Studio `npm run verify` 全量通过 1399 项。补充测试及调整后重跑构建、包预算、局部 ESLint、Tailwind 和 `npm test -- src/features/performance src/app/router/lazyRoutes.test.ts --maxWorkers=2`，65 项通过。
- 控制面 `uv run --locked --extra dev python scripts/check.py` 静态通过，初跑 2178 通过、288 跳过、3 失败。归档服务补充事务说明，嵌入应用覆盖数据库依赖时不连接默认库归档。用同一检查入口追加 `--tests tests/test_architecture_layers.py tests/test_sprint_metrics_scheduler.py tests/test_worker_lease_monitor.py tests/test_perf_api.py tests/test_perf_report.py tests/test_initial_schema_migration.py tests/test_generation_candidates_contract.py` 后 72 项通过。架构和调度日志测试复跑通过，仅剩已有生成链 17 个阶段与契约测试期待 14 个阶段不符。未更改生成链或放宽断言。
- 本机开发库按当前基线仅补建报告表并回读检查。控制面 OpenAPI 已加载两条路由，Studio 本地路由已加载。确认性能队列为空后重启性能 Worker，健康探针通过。
