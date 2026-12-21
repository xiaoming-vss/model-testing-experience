# 手动单用例报告

- 状态：现行
- 负责人：control-plane maintainer
- 最近复核：2026-12-14
- 关联：[ADR 0065](adr/0065-single-perf-run-report.md)、[Studio](../studio/performance-testing.md)、[运行指标](../perf-worker/README.md)、[验证命令](../commands.md)

## 部署与访问

控制面通过运行所属项目校验 read 权限。仅开放手动运行的报告。Studio 的历史列表和控制台使用同一个新标签页链接。旧运行可查询保留期内的时序，旧摘要缺少的接口统计显示为空。测试集继续使用原有报告。

Kubernetes 在控制面 Chart 的 `config.perf_reports.trusted_write_urls` 配置，默认空数组。用户仍选择一个监控接入。本地及 Compose 部署者在 `config/platform.toml` 的 `[control_plane.perf_reports]` 配置 `trusted_write_urls`，值为受信写入 URL 字符串数组，由 manage.py 生成运行配置。生产默认不允许读取。local 模式未显式配置时只信任主机 127.0.0.1 或 localhost、端口 19091、HTTP 标准写入路径。显式空数组关闭读取。只列出由管理员控制的稳定地址，建议使用固定地址并通过部署出站策略限制实际目标。不要信任用户控制的 DNS 名称或可转发任意请求的代理。

仅当当前接入启用、项目和接入 ID 匹配、写入地址与运行快照和受信清单均一致，才将末尾 /api/v1/write 替换为同源 /api/v1/query。禁用环境代理与跳转。复用 none、basic、bearer 或限定头 Authorization、X-Scope-OrgID、X-API-Key、X-Tenant-ID。接入需授予读取权限。查询失败保留执行结果，禁止通过报告请求指定监控目标或 PromQL。

## 浏览器接口

响应沿用 code、message、data。时间入参须带时区。执行范围优先取 result_json 的 Worker 原始时间，以免 MySQL 秒级时间舍入截断最后一批数据。接口 ID 按冻结链及步骤顺序从 s1 开始，仅在本次运行内有效。

| GET 路径 | 返回 |
|---|---|
| /v1/perf-runs/{runId} | 既有详情，含摘要、环境、迭代、数据文件和脱敏日志 |
| /v1/perf-runs/{runId}/report | startedAt、finishedAt、load、steps、criteria、confirmed、archiveStatus、archiveError、live、asOf。运行中以 last_over_time 查询请求计数、迭代计数和用例耗时。live.iterations 取各场景 k6 迭代计数之和，asOf 是查询时间。liveError 表示监控查询失败，尚无样本的字段省略。混合场景无可靠全局分位时不合并 |
| /v1/perf-runs/{runId}/metrics | 可传 from、to、重复 stepId（最多 8）、maxPoints（60 至 600，默认 600）。返回 from、to、resolutionSec、series、totals、source、quality、warnings。from、to 和 points 内的时间戳均为 Unix 毫秒。无起点时 pending。终态优先读快照 |

series 中每条含 metric、unit、stepId、scenario 和 points。空 stepId 代表用例层。点为时间戳与数值的二元组，null 断线。速率与失败率按各计数器相邻增量合并，窗口为 5 秒与分辨率的较大值，起始阶段取已有有效跨度。单点无法计算速率。耗时采用原始统计样点，秒转毫秒。全程验收使用已确认标准和 k6 阈值事实，HTTP 失败与步骤断言失败分开。时间筛选不重算全程指标。

## 持久化和故障

仅在已启用私有 S3 时，创建手动运行的事务预登记 perf_run_reports。后台独立于浏览器，终态至少 5 秒后以行锁和跳过锁定行认领，租期 10 分钟，旧代次不能发布。按 15 分钟写入 gzip JSON 分片，采用受控前缀 perf-reports/v1/运行标识/代次，MySQL 清单保存对象键、起止毫秒和 SHA-256。存储账户需具备前缀读取、写入、列举和删除权限。读取校验摘要。删除运行后后台回收该运行前缀及索引。

首次失败后依次延迟 5、15、60 秒重试。检查请求计数与摘要是否一致，缺片或监控写入错误时提示覆盖不全。ready 不保证每个步骤都有数据。没有可读快照时尝试原监控接入。在线单次响应限制 16 MiB、25 万样点，归档读取累计解压上限 48 MiB，超限请缩短窗口。归档失败不重跑压测。

预发布新库直接使用唯一基线。已初始化的本机开发库按命令矩阵检查并补建缺失的报告表，完成后再启动新服务。启用顺序为表结构、控制面、性能 Worker 和 Studio。旧 Worker 仍可完成回传。
