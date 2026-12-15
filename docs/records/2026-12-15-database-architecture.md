# 三阶段数据库架构整改验收

- 日期：2026-12-15
- 状态：隔离环境验证，未发布
- 负责人：平台维护团队
- 来源：dev 分支 214aace8 工作区、控制面模型、隔离 MySQL 8.4 和 RustFS 1.0.3
- 关联：[ADR 0068](../control-plane/adr/0068-database-governance.md)、[数据库维护流程](../control-plane/database-schema.md#数据库治理和恢复)、[验证命令](../commands.md)

## 第一阶段　约束与存量结构

首发前仍然只有 20261103_0001 基线。项目策略跟随所属项目删除。过期的孤立策略和异常数值阻断补齐。模拟旧库移除节点表、队列归属和追踪字段、调度索引、能力说明及性能耗时检查，重新补齐后差异为零。初次演练发现缺表时 Alembic 差异对象未包含独立索引，已改为从模型元数据创建整表。另行演练移除策略外键、归档表、标记列和节点索引，插入孤立策略确认拒绝写入，清除测试行后重复同步。

## 第二阶段　索引与归档

隔离的合成表有 20,000 行，每行 400 字符正文，按序号模 37 分配项目、模 13 为零标记 running，其余 completed，时间递增。对相同查询使用 IGNORE INDEX 对照，预热一次后执行 EXPLAIN ANALYZE。耗时取根节点最后一行返回时间。记录锁统计取相同事务内 performance_schema.data_locks 的 RECORD 条目数，包含索引锁及间隙锁，不能当作被锁业务行数。

| 查询 | 加入的索引列 | 扫描行数变化 | 耗时变化（ms） |
| --- | --- | ---: | ---: |
| 项目 p5 在途任务，共享锁，限制 10 行 | project_id, status, id | 127 → 10 | 0.322 → 0.0214 |
| 项目 p5 的 running 历史，最新 20 行 | project_id, status, created_at, id | 259 → 20 | 0.657 → 0.061 |
| 最近联系的 500 个节点 | last_seen_at | 20,000 → 500 | 14.3 → 0.629 |

共享锁场景的记录锁从 255 降至 11。对照采用合成表的项目时间索引，无法代表生产表分布、缓冲池或负载。保留原有支持未筛选状态的索引。四类详情在隔离库中验证预览、批量压缩、透明读取、还原和完整性。节点清理预览和应用不影响带标签节点。

## 第三阶段　监控、恢复与读写路径

Chromium 打开生产构建的五个运行中心页签，验证节点排空、项目策略保存和刷新、数据库指标展示。MySQL 专项验证连接池、状态和容量查询。本机 OTLP HTTP 接收器解码一条正常执行与一条失败执行的两个 span、两个直方图样本，未发现测试列名、表名或参数标记。没有连接线上观测系统。

单主继续承载授权、队列领取、状态变更和读后即写。后续依据真实实例读写负载、连接池占用、锁等待、慢查询及可容忍的复制延迟决定是否将历史统计迁往只读副本。模拟查询不足以支撑部署副本。

## 全仓回归

| 范围 | 通过数 | 覆盖 |
| --- | ---: | --- |
| 根目录 | 97 | Docker 编排、集成 Worker、MCP 双容器、附件和 Bug 选项 |
| Studio | 1,410 | npm run verify，238 个测试文件，含运行中心按需加载 |
| 控制面常规 | 2,215 | 排除 mysql、live，另有 3 个子断言通过 |
| 控制面 MySQL | 281 | 全量串行，独立 MySQL 8.4，含补齐、级联、归档损坏整批回滚和锁竞争 |
| 控制面存储 | 12 | 临时数据库和 RustFS 桶，含备份恢复后读取中文 API 响应 |
| AI Worker | 801 | 真实 Pi CLI、本地模型替身、签名下载中断恢复 |
| API/UI Worker | 308 | 完整 pytest |
| Integration Worker | 83 | 含 180 秒上传 |
| Perf Worker | 152 | 含 k6 |

合计 5,359 项通过，无失败或跳过。控制面分组互斥，未重复累计重跑和子断言。Ruff 检查与格式检查覆盖控制面源码、测试、脚本、单一基线及各 Worker，控制面 mypy 检查 739 个源码文件。Compose 渲染、6 个 Helm chart、25 组契约副本、文档和 Git 空白检查通过。Kubernetes 示例配置预检有 4 条管理员配置提示，Studio 测试出现样式表解析提示，Python 测试有依赖弃用及测试密钥长度等警告。

回归中修正 Pi 并发测试对 200 毫秒窗口的依赖，改为等待两个实际请求重叠。性能任务并发领取不假设先提交者先抢到锁，新增后续重试验证同一任务的剩余租约没有延长，使用性能域的 60 秒租约。消除数据库检查和基线模块之间的循环导入。上述修正后完整复跑对应项目。

仅在隔离环境执行 DDL、归档、节点清理和恢复。现有业务库、线上对象存储和集群没有执行这些操作。

## 模型审计快照

84 张业务表、1,110 列、163 个显式索引、115 个唯一约束、86 个外键、7 个检查约束。下列为模型声明，不含 Alembic 版本表及 MySQL 隐式创建的索引。可用 `python3 scripts/manage.py db indexes` 查看明细。前缀重叠列记录普通索引被其他键覆盖的情况，按索引名去重。实际保留和移除还需核对索引宽度、外键依赖与真实查询计划，本轮未自动删除。

| 表 | 列 | 显式索引 | 唯一约束 | 外键 | CHECK | 前缀重叠待复核 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| ai_executions | 4 | 1 | 0 | 1 | 0 | — |
| ai_generate_import_requests | 7 | 0 | 0 | 0 | 0 | — |
| ai_generate_imports | 29 | 3 | 1 | 1 | 2 | — |
| ai_generate_tasks | 16 | 8 | 1 | 1 | 0 | ix_ai_generate_tasks_project_id |
| ai_generation_attempts | 20 | 4 | 2 | 2 | 0 | ix_ai_generation_attempts_execution_id |
| ai_generation_candidates | 21 | 1 | 2 | 3 | 0 | — |
| ai_generation_review_receipts | 15 | 0 | 1 | 1 | 0 | — |
| ai_generation_stage_contents | 19 | 0 | 1 | 3 | 0 | — |
| ai_generation_stages | 7 | 0 | 1 | 1 | 0 | — |
| api_assert_rules | 12 | 1 | 2 | 1 | 0 | — |
| api_case_runs | 27 | 9 | 1 | 1 | 0 | ix_api_case_runs_case_id, ix_api_case_runs_project_id |
| api_case_runs_archive | 5 | 0 | 0 | 1 | 0 | — |
| api_cases | 20 | 2 | 1 | 1 | 0 | — |
| api_collection_run_items | 15 | 4 | 1 | 3 | 0 | — |
| api_collection_runs | 25 | 7 | 1 | 1 | 0 | ix_api_collection_runs_collection_id, ix_api_collection_runs_project_id |
| api_collections | 10 | 2 | 2 | 2 | 0 | — |
| api_environment_vars | 10 | 1 | 2 | 1 | 0 | ix_api_environment_vars_environment_id |
| api_environments | 10 | 0 | 2 | 1 | 0 | — |
| api_extract_rules | 12 | 1 | 2 | 1 | 0 | — |
| api_interface_match_confirmations | 8 | 0 | 1 | 1 | 0 | — |
| api_interface_match_receipts | 4 | 0 | 0 | 1 | 0 | — |
| api_interface_match_runs | 6 | 1 | 0 | 2 | 0 | — |
| api_interface_requirements | 4 | 1 | 1 | 2 | 0 | — |
| api_interfaces | 30 | 3 | 2 | 1 | 0 | — |
| auth_runtime | 8 | 0 | 0 | 0 | 0 | — |
| bug_activities | 11 | 1 | 1 | 1 | 0 | — |
| bug_zentao_attachments | 14 | 0 | 1 | 1 | 0 | — |
| bug_zentao_pushes | 19 | 0 | 2 | 1 | 0 | — |
| bug_zentao_sync_baselines | 9 | 0 | 1 | 1 | 0 | — |
| bugs | 26 | 5 | 2 | 1 | 0 | ix_bugs_project_id |
| file_verifications | 10 | 2 | 1 | 0 | 0 | — |
| function_case_push_operations | 17 | 2 | 3 | 1 | 0 | — |
| function_case_push_requests | 8 | 0 | 1 | 0 | 0 | — |
| function_case_remote_identities | 9 | 1 | 2 | 0 | 0 | — |
| function_test_cases | 12 | 2 | 2 | 1 | 0 | — |
| function_test_suites | 8 | 1 | 2 | 1 | 0 | — |
| integration_claim_receipts | 6 | 1 | 0 | 1 | 0 | — |
| integration_connections | 17 | 3 | 2 | 0 | 0 | — |
| integration_job_steps | 22 | 3 | 1 | 1 | 0 | — |
| integration_jobs | 35 | 6 | 5 | 0 | 0 | — |
| integration_restore_reviews | 12 | 1 | 2 | 0 | 0 | — |
| integration_runtime | 7 | 0 | 0 | 0 | 0 | — |
| integration_worker_presence | 6 | 2 | 0 | 0 | 0 | — |
| login_rate_limits | 7 | 0 | 1 | 0 | 0 | — |
| monitoring_connections | 11 | 1 | 2 | 1 | 0 | ix_monitoring_connections_project_id |
| perf_cases | 14 | 4 | 2 | 2 | 0 | ix_perf_cases_project_id, ix_perf_cases_suite_id |
| perf_run_reports | 8 | 1 | 0 | 0 | 0 | — |
| perf_runs | 36 | 10 | 1 | 1 | 2 | ix_perf_runs_case_id, ix_perf_runs_project_id, ix_perf_runs_status |
| perf_runs_archive | 5 | 0 | 0 | 1 | 0 | — |
| perf_suite_run_items | 15 | 4 | 1 | 1 | 0 | — |
| perf_suite_runs | 26 | 8 | 1 | 1 | 0 | ix_perf_suite_runs_project_id, ix_perf_suite_runs_suite_id |
| perf_suites | 8 | 2 | 2 | 1 | 0 | ix_perf_suites_project_id |
| project_dispatch | 4 | 0 | 0 | 1 | 1 | — |
| project_members | 5 | 1 | 1 | 2 | 1 | — |
| project_skill_spaces | 11 | 1 | 2 | 1 | 0 | — |
| projects | 7 | 0 | 2 | 0 | 0 | — |
| requirement_generation_chains | 5 | 0 | 2 | 2 | 0 | — |
| requirement_software_repositories | 8 | 1 | 1 | 2 | 0 | — |
| requirements | 12 | 0 | 2 | 1 | 0 | — |
| resource_bindings | 19 | 2 | 2 | 0 | 0 | — |
| revoked_access_tokens | 3 | 1 | 0 | 1 | 0 | — |
| service_authorizations | 5 | 0 | 2 | 3 | 0 | — |
| shared_services | 13 | 1 | 2 | 1 | 0 | ix_shared_services_project_id |
| software_repositories | 17 | 0 | 2 | 1 | 0 | — |
| sprint_daily_metrics | 31 | 0 | 1 | 0 | 0 | — |
| sprints | 9 | 0 | 2 | 1 | 1 | — |
| stored_files | 21 | 4 | 1 | 0 | 0 | — |
| test_data_versions | 4 | 0 | 2 | 1 | 0 | — |
| test_order_entries | 18 | 7 | 2 | 1 | 0 | ix_test_order_entries_order_id |
| test_order_entry_visualizations | 7 | 0 | 2 | 3 | 0 | — |
| test_order_visualization_batches | 8 | 1 | 2 | 1 | 0 | — |
| test_orders | 8 | 4 | 2 | 2 | 0 | ix_test_orders_project_id, ix_test_orders_sprint_id |
| ui_element_groups | 9 | 0 | 2 | 1 | 0 | — |
| ui_elements | 14 | 1 | 2 | 1 | 0 | — |
| ui_test_case_runs | 27 | 8 | 1 | 1 | 0 | ix_ui_test_case_runs_case_id, ix_ui_test_case_runs_project_id |
| ui_test_case_runs_archive | 5 | 0 | 0 | 1 | 0 | — |
| ui_test_cases | 10 | 2 | 2 | 1 | 0 | — |
| ui_test_suite_run_items | 16 | 3 | 1 | 2 | 0 | — |
| ui_test_suite_run_items_archive | 5 | 0 | 0 | 1 | 0 | — |
| ui_test_suite_runs | 29 | 7 | 1 | 1 | 0 | ix_ui_test_suite_runs_project_id, ix_ui_test_suite_runs_suite_id |
| ui_test_suites | 15 | 2 | 2 | 2 | 0 | — |
| users | 20 | 1 | 5 | 0 | 0 | — |
| worker_nodes | 6 | 1 | 0 | 0 | 0 | — |
| worker_tasks | 17 | 6 | 2 | 0 | 0 | — |


## 第二阶段业务验收补充

2026-12-15 在本地运行实例、隔离队列和切换前备份重建的 MySQL 升级副本上开展验收。控制面常规业务 261 项，MySQL 调度、恢复和业务分支 87 项，API/UI 执行器和轮询 128 项，本地 k6 2 项，AI 功能用例生成 154 项，Pi CLI 与取消 6 项。共 638 项通过。外部模型使用本地替身，未写入外部业务系统。

- 浏览器验证管理员运行中心五个页签。MySQL 8.4 的全局状态查询未返回死锁计数，已改用启用的 InnoDB 指标。实测面板与实例计数一致，权限不足时其他统计仍可用。修复后另跑 54 项相关验证和静态检查，和前述专项存在重叠，未重新执行全仓回归。
- 通过升级副本只读服务核对 8 份 API 集合报告、14 份 UI 套件报告、19 条性能运行详情，其中 12 条另查手动报告。原状态与读取结果一致。
- 本机 AI 和性能节点在线，API/UI 和集成节点未登记在线。保留 1 条历史排队任务。独立启动的 API/UI Worker 实际领取并完成回环 HTTP 和 Chromium 任务，任务及运行状态均成功。该结果不代表正式队列的节点已恢复上线。
