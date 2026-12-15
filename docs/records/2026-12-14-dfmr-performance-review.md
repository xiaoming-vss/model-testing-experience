# 对接DFMR 性能用例候选评审

2026-12-14 · [打开需求](http://127.0.0.1:5173/requirements/9ba11e14-c897-43eb-b4e6-751182ade411)

基于材料 15d887f7、接口匹配 7720b70a 及 zata-manager 提交 204fa5cd。场景 d3b1bdff 由 GLM 生成，方案 3a70455e 与用例 d5ef33e6 由 DeepSeek 试生成。未采用、导入或执行。

## 评审结论

模型从 26 个接口中选择了 13 个，形成 8 个场景（P0 两个、P1 四个、P2 两个），引用 13 个源文件的 31 处代码位置。方案阶段保留全部 8 个场景，生成 14 份方案。14 条用例含 19 个请求步骤，直接覆盖 9 个接口（34.6%）。本轮没有指定接口、场景或用例数量。首次用例生成因固定请求速率方案使用多步骤而失败，重试仅补充平台格式约束。

**建议先保留为候选。** 心跳写热点、回调扇出、轮询读放大三类假设有源码定位和具体观测方法。源码仅覆盖 zata-manager，未核查另两个仓库的服务端实现。模型给出的风险是待验证假设。14 条均通过控制面结构校验和使用占位文件名的离线 YAML 解析，所有步骤均有 HTTP 200 与 JSON 校验。未校验实际数据、响应字段或系统吞吐。

### 采用前需要处理

1. **鉴权与数据。** 9 个直接覆盖的接口均声明安全要求，19 个步骤的 headers 均为空。先配置鉴权变量、准备 25 组数据绑定及写操作隔离与清理。C6 用 data_id 填 taskId，C7 使用 task_row_id，应先核对外部任务 ID 和内部行 ID 的映射。
2. **验收目标。** P1（方案编号）的心跳 P95 ≤ 300000 ms 误用了“连续 5 分钟无心跳才判超时”。应分别验证接口响应时间和业务超时判定。其余 36 项指标目标来自模型建议，未获需求确认。
3. **负载真实性。** P13 写明 50 读、10 写，C13 实际每次迭代先读一次再写一次，无法形成 5∶1 的负载。应拆分读写链并分配权重。P4 设计 200 个 Episode，C4 的切片数组只提供一个元素，无法验证计划中的批量扇出。C6 只触发入队，需另观测消费队列和实际派发耗时。
4. **遗漏。** 4 个场景关联接口未进入请求步骤。另有 13 个未被场景直接引用，其中 5 个在分析缺口中说明理由，8 个未逐项交代。优先复核切片模型任务分组、节点状态轮询、切片分页以及上传进度写入，再决定哪些需要补测。后台消费或巡检用观测指标验证，避免仅为覆盖率重复调用内部接口。

## 接口覆盖明细

以 26 个接口 ID 去重。S 为场景引用，P 为方案关联到的场景范围，C 为用例中出现的请求步骤。请求步骤表示设计覆盖，不代表已调用或验证。

| 接口 | 场景 | 方案 | 用例 | 说明 |
|---|---|---|---|---|
| POST `/login` Casdoor_Login | — | — | — | 分析列出缺口或排除理由 |
| GET `/api/zata-manager/video-data/slice-data/model-tasks` 当前采集数据的切片模型任务（按语义切片数据分组） | — | — | — | 未见逐项说明 |
| PUT `/api/zata-manager/video-data/cleaning/{dataId}/retry` 用户重新数据清洗 | S7 | P12 | C12 | 已有步骤 |
| POST `/api/zata-manager/local-server/files/upload-init` 初始化 local-server 原始文件、结果目录和产物上传地址 | — | — | — | 未见逐项说明 |
| GET `/api/zata-manager/task/node-stage-message` 查询数据当前最新节点信息 | — | — | — | 未见逐项说明 |
| PUT `/api/zata-manager/model-process/sub/{modelTaskId}/retry` 模型任务重试 | S4 | P7 | — | 场景关联，未生成直接请求 |
| POST `/api/zata-manager/video-data/slice/{dataId}` 请求启动数据切片任务 | S6 | P10、P11、P14 | C10、C14 | 已有步骤 |
| POST `/api/zata-manager/task/complete` 通知任务完成 | S2、S3 | P4、P5、P6、P14 | C4、C5、C6、C14 | 已有步骤 |
| GET `/api/zata-manager/tasks/{id}` 获取任务详情 | S8 | P13 | C13 | 已有步骤 |
| POST `/api/zata-manager/local-server/video-data` local-server 创建采集记录（设备上传或页面手工上传） | S7 | P12 | — | 场景关联，未生成直接请求 |
| POST `/api/zata-manager/task/progress` 上报任务进度（含心跳） | S1、S4 | P1、P2、P3、P7、P14 | C1、C2、C3、C7、C14 | 已有步骤 |
| PUT `/api/zata-manager/video-data/slice/{dataId}/retry` 重试失败的数据切片任务 | S6 | P10、P11、P14 | C11 | 已有步骤 |
| PUT `/api/zata-manager/tasks/{id}/keep-jobs` 更新任务并保留作业 | S8 | P13 | C13 | 已有步骤 |
| PUT `/api/zata-manager/video-data/cleaning/{dataId}/result` 更新数据清洗结果 | — | — | — | 未见逐项说明 |
| GET `/api/zata-manager/files/presign` 获取预签名URL | — | — | — | 分析列出缺口或排除理由 |
| GET `/api/zata-manager/video-data/slice-data/list` 切片信息查询 | — | — | — | 未见逐项说明 |
| POST `/api/zata-manager/local-server/video-data/upload-progress` local-server 本地上传进度上报（设备或页面来源） | — | — | — | 未见逐项说明 |
| GET `/api/zata-manager/video-data/slice-data/model-progress` 查询模型任务进度 | S5 | P8、P9、P14 | C8、C9、C14 | 已有步骤 |
| GET `/api/zata-manager/video-data/cleaning/{dataId}/result` 获取数据清洗结果 | — | — | — | 未见逐项说明 |
| POST `/api/zata-manager/files/multipart/complete` 通知后端合并所有分片，完成上传（scene 支持 video_collect/space_video，parts 可选，不传则后端自动查询） | S7 | P12 | — | 场景关联，未生成直接请求 |
| PUT `/api/zata-manager/video-reviews/{id}` 更新单个 video review | — | — | — | 分析列出缺口或排除理由 |
| GET `/api/zata-manager/video-reviews` 获取 video review 列表 | — | — | — | 分析列出缺口或排除理由 |
| POST `/api/v1/dfmr/tasks` 提交计算任务 | S3 | P6 | — | 场景关联，未生成直接请求 |
| GET `/api/zata-manager/model-process/{dataId}` 模型任务结果查询 | S5 | P8、P9、P14 | C9 | 已有步骤 |
| GET `/api/zata-manager/tasks/{id}/video-data/{dataId}/m3u8` 获取任务下视频数据的模型结果 | — | — | — | 分析列出缺口或排除理由 |
| POST `/api/zata-manager/tasks/{id}/video-data` 创建视频采集数据 | — | — | — | 未见逐项说明 |

## 场景与源码证据

### S1 P0 DFMR模型任务心跳上报写热点与聚合锁竞争（清洗/切片/模型处理三阶段统一心跳）

待验证假设：四个二级开关开启时每 Episode 下发 4 个独立模型任务（b-063），心跳并发量=在途任务数（episode 数×开关数×在途数据数）线性增长；同一条数据的多类型心跳并发触发同一事务内 FOR UPDATE 行锁竞争，p99 延迟随并发恶化；极端情况下心跳被锁等待阻塞叠加网络抖动可能逼近 5 分钟阈值造成误判超时（任务被置 TIMEOUT=失败），违反 b-073/b-077 的状态口径

源码定位：`internal/service/task_manager.go#L637–672`、`internal/service/model_annotation_callback.go#L36–61`、`internal/repository/video_model_task.go#L553–586`、`internal/repository/video_model_task.go#L812–838`、`internal/repository/video_model_task.go#L1408–1427`

### S2 P0 切片完成回调内联派发：Episode×开关扇出建任务+experiences基线S3校验（长事务+外部依赖）

待验证假设：完成回调同步链路含 2 次全量递归 S3 ListObjects + N×M 行级 INSERT/UPDATE（N=Episode 数，M=开启开关数 0~4），Episode 数大（数百级）或 S3 延迟高时回调耗时线性放大并长时间持有本地事务；DFMR 回调重试/重放会在同一数据上重入该链路，与心跳写（场景1）竞争行锁；S3 异常时基线补齐失败导致回调失败、任务停在切片成功但模型未下发

源码定位：`internal/service/task_manager.go#L977–1025`、`internal/service/task_manager.go#L860–920`、`internal/service/task_manager.go#L1845–1880`、`internal/service/model_annotation_submit.go#L221–285`

### S3 P1 DFMR 派发队列串行消费吞吐：提交延迟放大等待模型处理时长

待验证假设：派发消费为单协程串行 HTTP：DFMR Submit p95 超过约 0.5s 时单轮 100 条消费超过 50s，队列积压使“等待中”时长按队列位次线性放大；每条派发附带 1 次存储配置查询+1 次聚合写事务，DB 写放大系数约 4×N；积压与场景1/场景2 的锁竞争叠加后，平台侧“等待模型处理”可能远长于 DFMR 实际排队时间

源码定位：`internal/service/model_dfmr_dispatch.go#L16–19`、`internal/service/model_dfmr_dispatch.go#L90–133`、`internal/service/model_dfmr_dispatch.go#L150–190`、`internal/repository/video_model_task.go#L176–215`

### S4 P1 5分钟心跳超时巡检：跨租户 FOR UPDATE 扫描与心跳/重试的锁竞争

待验证假设：在途任务达数千级时，巡检事务的 FOR UPDATE 锁定行数与聚合次数线性增长，单轮持锁时间变长；虽候选行（已超时）不应被活跃心跳触碰，但同数据的聚合写与活跃任务心跳的 FOR UPDATE 存在同一 collect_data 行/任务行上的锁竞争；巡检事务变长会延迟超时判定，进而延后用户可见的失败与可重试时机（重试接口按 FAILED/TIMEOUT 状态校验）

源码定位：`internal/service/model_process.go#L27–32`、`internal/scheduler/scheduler.go#L194–210`、`internal/service/model_process.go#L1227–1252`、`internal/repository/video_model_task.go#L2088–2155`、`internal/repository/video_model_task.go#L2186–2201`

### S5 P1 模型处理弹窗轮询读：宽行（result_files 大字段）+排序的分页查询

待验证假设：任务执行中前端按固定间隔轮询弹窗接口（间隔为假设 2~5s）；当 result_files/dfmr_result_payload 被心跳或完成回调写入大 JSON 后，宽行+ORDER BY 的分页查询在并发轮询下触发 sort_buffer 溢出（MySQL 1038）或大 I/O，响应体膨胀放大网关带宽；同一数据被多用户打开弹窗时读放大叠加

源码定位：`internal/service/slice_query.go#L225–330`、`internal/service/slice_query.go#L332–356`、`internal/repository/video_model_task.go#L1126–1150`、`internal/repository/video_model_task.go#L1152–1200`、`internal/repository/video_model_task.go#L1217–1228`

### S6 P1 人为触发切片启动/重试：版本链事务内同步提交 DFMR（30s 超时）

待验证假设：DFMR Submit 延迟直接叠加到人为触发 API 时延（上限 30s）；多数据并发点击切片时版本链 MAX+INSERT 模式在 work_data_version 上产生写竞争与锁等待；提交失败立即置失败将把慢响应转化为用户可见的切片失败，促发重试风暴放大 DB 与 DFMR 压力

源码定位：`internal/service/slice.go#L254–368`、`internal/service/slice.go#L396–441`、`internal/service/slice.go#L443–560`、`internal/service/dfmr_client.go#L194–205`

### S7 P2 清洗自动下发与启动补偿：逐条串行 DFMR 提交的批处理吞吐

待验证假设：发版窗口积压大量等待清洗数据（假设 1 万行）时，逐条串行提交（每条含 3 次查询+1 次 HTTP，最坏 30s）使补偿总时长可达小时级，期间新上传数据的自动下发与新清洗重试共享同一 DFMR 端点与 DB 连接池；提交失败批量置清洗失败会造成集中失败告警与人工重试压力

源码定位：`internal/service/cleaning_dfmr_resubmit.go#L23–95`、`internal/scheduler/scheduler.go#L57–71`

### S8 P2 任务配置读与开关写：recognitionEnabled 关联聚合读取与全量更新

待验证假设：任务详情页为高频入口且每次读取执行多表关联装配，多用户并发打开任务详情时 DB 读放大；keep-jobs 更新时前端可能整表提交（含 recognitionEnabled），后端按开启子开关派生 aiCapabilities 整体覆盖写入，写入本身轻量，但读取聚合是主要负载

源码定位：`internal/repository/task.go#L41–52`、`internal/service/data_mcap_convert.go#L3–36`

## 方案与用例对应关系

| 方案 | 场景 | 负载 | 数据集数 | 对应用例 | 步骤数 |
|---|---|---|---:|---|---:|
| P1 心跳写热点基线：4 VU 固定并发测量 POST /task/progress 稳态成本 | S1 | vus | 2 | C1 心跳写热基线：4 VU 稳态上报模型心跳的单请求成本与行锁基线 | 1 |
| P2 心跳写热点阶梯并发：4→16→64→128 VU 找行锁竞争拐点 | S1 | staged_vus | 2 | C2 心跳写热阶梯并发：4→16→64→128 VU 寻找拐点 | 1 |
| P3 心跳稳定性 60 分钟：50 次心跳/s 恒定到达率与误判超时观测 | S1 | request_rate | 1 | C3 心跳稳定性 60 分钟：恒定到达率下的心跳成功率与超时误判观测 | 1 |
| P4 切片完成回调扇出基线：2 VU 固定并发、200 Episode×4 开关 | S2 | vus | 2 | C4 切片完成回调扇出基线：单 Episode 回调的同步建任务与 S3 校验成本 | 1 |
| P5 切片完成回调尖峰：DFMR 批量重放 8 并发回调压测 | S2 | staged_vus | 1 | C5 切片完成回调尖峰：8 并发回调模拟 DFMR 批量重放 | 1 |
| P6 DFMR 派发队列排空：20 VU 持续入队下的串行消费吞吐 | S3 | vus | 2 | C6 DFMR 派发队列排空：切片完成回调登记派发动作的入队吞吐 | 1 |
| P7 超时巡检与心跳并发：2000~5000 RUNNING 行下 FOR UPDATE 扫描竞争 | S4 | request_rate | 2 | C7 超时巡检并发期心跳：巡检窗口内活跃心跳的可用性与错误率 | 1 |
| P8 模型处理弹窗轮询：20 次/s 到达率下宽行分页读 | S5 | arrival_rate | 2 | C8 模型处理弹窗轮询：到达率驱动下 episode 分组进度读 | 1 |
| P9 模型处理弹窗并发打开尖峰：40 VU 集中轮询 | S5 | staged_vus | 1 | C9 弹窗并发打开尖峰：分组进度读与宽行分页读双入口集中轮询 | 2 |
| P10 人为触发切片：10 并发下同步提交 DFMR 的启动时延 | S6 | vus | 1 | C10 人为触发切片：并发启动下版本链写入与同步提交 DFMR 的时延 | 1 |
| P11 切片点击重试风暴尖峰：30 VU 与切片重试接口混合压测 | S6 | staged_vus | 1 | C11 切片重试风暴：已失败数据集中重试的提交时延与失败扩散 | 1 |
| P12 清洗自动下发与启动补偿 30 分钟稳定性：逐条串行提交吞吐 | S7 | vus | 2 | C12 清洗补偿稳定性：积压重试接口在长时间窗口内的提交吞吐与错误率 | 1 |
| P13 任务详情读与开关写混合：50 读 + 10 写的关联装配放大 | S8 | vus | 2 | C13 任务配置读与开关写：详情关联装配读与 recognitionEnabled 整体写入 | 2 |
| P14 混合业务启动率：心跳/弹窗轮询/切片完成回调/切片启动 四链并行 | S1、S2、S5、S6 | mixed_arrival | 4 | C14 混合业务启动率：心跳、弹窗轮询、切片完成回调、切片启动四链并行 | 4 |

## 用例阶段报告的缺口

- 所有步骤都无法注入 Casdoor Bearer 鉴权头（输入 envNames 为空） · envNames 为空数组，而 zata-manager 所有被测接口的 security 均为 BearerAuth；用例不得引用未声明的环境变量，也不得硬编码 token · 由环境侧提供 token 变量名后回填各步骤 headers.Authorization，其余用例内容不变
- 心跳与切片回调类方案的预置数据、S3 模拟端无法用接口表达（hb-baseline-fixed、hb-ladder-concurrency、hb-stability-60m、slicing-fanout-baseline、slicing-fanout-spike、dispatch-drain-backlog、mixed-business-launch） · 需预置 200 Episode×4 类任务行（collect_data/work_video_model_task）、50/200/1000 Episode 的 slicing 明细、prepared_episodes/experiences 目录与可注入延迟的 S3 模拟端，这些无对应接口且涉及 multipart/文件操作 · 环境侧提供数据预置与清理脚本、moto/minio 延迟注入能力后执行；接口级步骤保持现状
- 数据列无法表达的心跳业务参数（progress、model_type、心跳间隔） · timeout_running_task_corpus 无 model_type 与 progress 列，只能取常量 depth/50；hb_ladder_type_rotation.heartbeat_interval_sec 无法映射到步骤 thinkTimeMs，阶梯只能固定 1000ms；hb_mixed_task_corpus 亦无 progress 列 · 补齐任务类型、进度、分阶段间隔数据列，或以多轮用例分别覆盖 1s/10s/30s 心跳间隔
- DFMR 服务端实现、真实心跳间隔与 worker 并发不可核实，影响 hb-*、dispatch-drain-backlog 与 mixed-business-launch 速率 · pins 源码仅为 zata-manager（ba6bd524），DFMR 仓库 e431f755 无源码；design 中 1s/10s/30s 间隔、4/16/64 在途数据档位与 55/25/12/8 权重均为假设，用例中的 thinkTimeMs=1000 由此推导 · 向 DFMR 索取实测心跳间隔与并发规模，或压测前用平台侧心跳统计校准 thinkTimeMs 与到达率
- dispatch-drain-backlog 仅能覆盖派发动作入队侧 · 队列排空为后台串行消费，无平台侧 HTTP 入口；DFMR 提交接口 POST /api/v1/dfmr/tasks 必填 storageConfig 的 accessKeyId/secretAccessKey 与 endpointUrl，属凭据与绝对 URL，用例禁止写入；5000 条 PENDING 派发动作与 lease_until 无法通过接口预置；dispatch_action_backlog 无 dfmr_task_id 列，回调 taskId 暂以 data_id 占位 · 由环境侧提供 DFMR 模拟端与脱敏配置占位变量、补充 dfmr_task_id 数据列后补齐提交侧步骤，或改为 DB 观测方式单独执行排空时延
- slicing 完成回调只能表达单 Episode（slicing-fanout-baseline、slicing-fanout-spike、dispatch-drain-backlog、mixed-business-launch） · 回调 slicing[] 无法按 episode_count/switch_mask 循环展开为 N×M，sliceNo 只能由任务/数据 ID 派生；slicing_s3_dir_baseline 的基线目录状态与 S3 延迟档位在请求中无字段可传 · 改用环境侧回调生成器按 50/200/1000 Episode 与 0~4 开关构造 payload，重新执行扇出规模，替换接口级单元素步骤
- timeout-watch-lock-scan 的巡检主体无 HTTP 接口，观测项只能走 DB · MarkTimeoutAllTenants 由调度器每 10s 触发，用例仅能以请求速率施加心跳并发；巡检事务时长、FOR UPDATE 持锁时间、误判 TIMEOUT 落库数与超时判定延迟均无响应字段 · 环境侧开放 performance_schema/lock waits 与 work_video_model_task 只读观测，并把「巡检批次」列为步骤外硬性条件
- 轮询行为参数为假设（model-progress-poll-arrival、model-progress-spike） · 前端实际轮询间隔（2s/5s）、是否退避、是否按 episode 增量拉取、并发打开弹窗数均未核实；poll_wide_row_baseline 的 200KB result_files 宽行基线无接口可写 · 由前端确认轮询策略、运营确认并发弹窗规模后校准到达率与 VU，环境侧预置宽行数据
- slice-start-retry-spike 的启动与重试无法在同一 chain 混合，混合权重无表达方式 · 重试接口前置状态为 SPLIT_FAIL，与启动接口（清洗完成待校验）互斥，单 chain 内固定顺序无法体现权重；2501f17a 的错误率门槛只能由 slice-start-concurrency 覆盖 · 如需按比例混合，改为执行器支持的多 chain 权重配置，或提供已置 SPLIT_FAIL 的数据基线后单列一条启动 chain
- cleaning-compensation-stability 的依赖与接口归属缺口 · 启动补偿扫描无 HTTP 入口；multipart/complete 需要真实 S3 会话的 objectKey/uploadId，local-server 创建需要 jobId，均不在 cleaning_upload_payloads 声明列；0e98fcaf/deec6e27/4b1c8852 的路径与方法归属未逐一确认 · 确认三接口映射，并由环境侧预置 multipart 会话与 jobId 数据列后补充上传链步骤
- task-config-mixed-rw 的必填项与读写比例无法完全表达 · keep-jobs 必填 title/sceneId 不在数据列（取常量 title=perf-task-{task_id}、sceneId=1），recognitionEnabled 四个子开关只能取同一 recognition_enabled 列值，ai_capabilities 列无对应请求字段；50 读:10 写比例在单 VU 迭代内固定为 1:1 · 补充 sceneId/title/子开关粒度数据列，或以多 chain 权重表达读写比例后更新用例
- request_rate 方案与 per_vu/exclusive 数据集的绑定口径（hb-stability-60m、timeout-scan-heartbeat-load） · hb_stab_task_corpus 与 timeout_running_task_corpus 为 per_vu+exclusive，而按速率驱动的模型会动态扩缩 VU，需明确数据行与 VU 的绑定关系，避免同一任务行被多 VU 复用或提前耗尽 · 确认执行器在速率模型下的数据分配策略，必要时改为 iteration 级唯一切片
- 环境容量、性能阈值与隔离条件不进入用例（limits 为空） · hb-ladder-concurrency 峰值 128 VU、mixed-business-launch 总 maxVUs 240 等取值可能超出未确认的 DB 连接池、DFMR 受理能力与压测机规格；p95/错误率门槛、行锁等待、慢查询、sort_buffer、TIMEOUT 落库数、独立 tenant_id 隔离与压测后清理（work_video_model_task/collect_data/work_data_slicing_info/work_data_version）均无对应字段 · 环境侧提供容量上限、观测权限与清理脚本后复核所有用例的数据隔离与并发口径
- 无方案接口未覆盖（video-reviews 224bb786/2cc5133c、m3u8 dfedfc5f、Casdoor 登录 11a2b7e4、files/presign 88658b6b） · design 未为这些接口产出方案，故无法生成对应链；其中 m3u8 预签名扇出与 video-reviews 列表聚合仍属未评估风险 · 补充源码证据与性能方案后单独生成用例，本轮按业务价值不覆盖
