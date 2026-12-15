# 对接DFMR · 多仓库性能候选复评

2026-12-14 · [需求画布](http://127.0.0.1:5173/requirements/9ba11e14-c897-43eb-b4e6-751182ade411) · [上轮评审](2026-12-14-dfmr-performance-review.md)

**建议继续保留为候选。** 生成用例覆盖了原有 9 个接口并新增 14 个。尚未采用、导入或执行。覆盖以冻结清单中的接口 ID 去重，直接覆盖指生成步骤引用了该接口。指标不反映请求成功率或系统性能。

| 项目 | 上轮 | 本轮 |
|---|---:|---:|
| 接口清单 | 26 | 26 |
| 源码仓库 | 1 | 3 |
| 场景数 | 8 | 23 |
| 场景关联接口 | 13（50.0%） | 23（88.5%） |
| 方案 / 用例 | 14 / 14 | 28 / 28 |
| 请求步骤 | 19 | 44 |
| 直接覆盖 | 9（34.6%） | 23（88.5%） |
| 需要 Bearer 的步骤带有环境占位符 | 0 / 19 | 41 / 41 |
| 需绑定的数据集 | 25 | 44 |
| 按接口逐项未交代去向 | 8 | 0（综合三阶段） |

按未舍入数计算，直接覆盖率增加 53.8 个百分点。两轮沿用材料 15d887f7、接口清单 7720b70a、GLM 场景分析和 DeepSeek 方案及用例生成。均未指定接口类型及用例条数。输入仓库、生成规则和校验均有变化，单次对比无法分离各项贡献。

## 生成依据

- 场景 49db28eb 使用三个独立检出的冻结提交。zata-manager 204fa5cd 有 36 条引用，zata-dfmr df214afc 有 5 条，zata-rbac 88897fb4 有 2 条。合计 43 条引用，按提交、文件和行范围去重后为 38 处，涉及 22 个文件。校验覆盖文件边界和行号，未逐条人工证明风险成立。
- 新证据涉及 DFMR 回调节奏、计算提交与工作流创建，以及登录请求向 Casdoor 的转发。场景层未解释清洗结果 GET、PUT，后续方案和用例说明了缺口，两项仍为待补充。
- 方案 f6834445 包含 7 份混合模型，73 个指标目标全部标为建议。初次生成包含零目标阶段，统一模型输出规格与正式校验后重试，降至零由 finalDownSec 表达。
- 用例 552be8d7 对应上述方案。使用虚拟文件名离线组装 28 份 YAML，均通过结构解析。未绑定真实文件，未访问被测接口。44 步均包含业务校验，未使用跨步骤响应提取。

## 主要复核事项

1. 运行环境中没有可供本次用户使用且已配置 PERF_BEARER_TOKEN 的环境。41 个请求的占位符正确不代表令牌有效。另 3 步对应登录与 DFMR 提交。DFMR 提交的存储凭据字段使用常量，应改用受控变量并核验隔离环境。
2. 面板提示 20 份方案需要复核，均含非只读方法。核对 44 组数据绑定、独占行数、租户隔离、状态转换及清理。部分声明列未在 HTTP 步骤直接使用，例如回调中的 resultFileCount，需要核对是否用于外部造数。
3. 方案 1–4 使用固定请求速率并允许多个 VU，不能证明“单并发”。方案 14 使用并发混合链，无法保证清洗重试、切片启动按顺序执行。任务配置读写已拆为独立链，比例仍为建议。
4. 方案 9 的 S3 延迟注入需要外部环境配合。两组成功回调的请求内容相同，负载不同，不能据此归因延迟。正式执行前需确认注入和基准对照组。
5. 补齐清洗结果接口的任务 ID、清洗结果大字段和修改前后的数据恢复方案。上传初始化由模型判为无需独立压测，仍应由业务确认。

## 逐接口对照

表中数字为本轮候选顺序。旧版与本轮均按步骤引用判定。

| 方法与路径 | 上轮 | 本轮 | 场景 | 方案 | 用例 |
|---|---|---|---|---|---|
| POST `/login` | — | 直接请求 | 23 | 27 | 27 |
| GET `/api/zata-manager/video-data/slice-data/model-tasks` | — | 直接请求 | 10 | 5、18 | 5、18 |
| PUT `/api/zata-manager/video-data/cleaning/{dataId}/retry` | 直接请求 | 直接请求 | 6 | 14 | 14 |
| POST `/api/zata-manager/local-server/files/upload-init` | — | 无需压测 | — | — | — |
| GET `/api/zata-manager/task/node-stage-message` | — | 直接请求 | 20 | 25 | 25 |
| PUT `/api/zata-manager/model-process/sub/{modelTaskId}/retry` | — | 直接请求 | 5 | 12、13、28 | 12、13、28 |
| POST `/api/zata-manager/video-data/slice/{dataId}` | 直接请求 | 直接请求 | 3 | 3、10、14 | 3、10、14 |
| POST `/api/zata-manager/task/complete` | 直接请求 | 直接请求 | 2 | 2、8、9、28 | 2、8、9、28 |
| GET `/api/zata-manager/tasks/{id}` | 直接请求 | 直接请求 | 18 | 5、24 | 5、24 |
| POST `/api/zata-manager/local-server/video-data` | — | 直接请求 | 15 | 22 | 22 |
| POST `/api/zata-manager/task/progress` | 直接请求 | 直接请求 | 1 | 1、6、7、13、28 | 1、6、7、13、28 |
| PUT `/api/zata-manager/video-data/slice/{dataId}/retry` | 直接请求 | 直接请求 | 7 | 14 | 14 |
| PUT `/api/zata-manager/tasks/{id}/keep-jobs` | 直接请求 | 直接请求 | 19 | 24 | 24 |
| PUT `/api/zata-manager/video-data/cleaning/{dataId}/result` | — | 待补充 | — | — | — |
| GET `/api/zata-manager/files/presign` | — | 直接请求 | 17 | 22 | 22 |
| GET `/api/zata-manager/video-data/slice-data/list` | — | 直接请求 | 9 | 5、17 | 5、17 |
| POST `/api/zata-manager/local-server/video-data/upload-progress` | — | 直接请求 | 16 | 22、23 | 22、23 |
| GET `/api/zata-manager/video-data/slice-data/model-progress` | 直接请求 | 直接请求 | 8 | 15、16、28 | 15、16、28 |
| GET `/api/zata-manager/video-data/cleaning/{dataId}/result` | — | 待补充 | — | — | — |
| POST `/api/zata-manager/files/multipart/complete` | — | 直接请求 | 13 | 21 | 21 |
| PUT `/api/zata-manager/video-reviews/{id}` | — | 直接请求 | 22 | 26 | 26 |
| GET `/api/zata-manager/video-reviews` | — | 直接请求 | 21 | 5、26 | 5、26 |
| POST `/api/v1/dfmr/tasks` | — | 直接请求 | 4 | 4、11 | 4、11 |
| GET `/api/zata-manager/model-process/{dataId}` | 直接请求 | 直接请求 | 11 | 5、19 | 5、19 |
| GET `/api/zata-manager/tasks/{id}/video-data/{dataId}/m3u8` | — | 直接请求 | 12 | 5、20 | 5、20 |
| POST `/api/zata-manager/tasks/{id}/video-data` | — | 直接请求 | 14 | 22 | 22 |

## 方案与用例

| 序号 | 方案 | 模型 | 对应用例 | 步骤数 |
|---|---|---|---|---:|
| 1 | 基准-模型任务心跳单并发单请求成本 | request_rate | 1 基准-模型任务心跳单并发单请求成本 | 1 |
| 2 | 基准-模型任务成功回调单并发单请求成本 | request_rate | 2 基准-模型任务成功回调单并发单请求成本 | 1 |
| 3 | 基准-切片启动单并发端到端成本 | request_rate | 3 基准-切片启动单并发端到端成本 | 1 |
| 4 | 基准-DFMR 提交接口单并发受理成本 | request_rate | 4 基准-DFMR 提交接口单并发受理成本 | 1 |
| 5 | 基准-只读接口六链低速率对照 | mixed_arrival | 5 基准-只读接口六链低速率对照 | 6 |
| 6 | 心跳并发阶梯（10→30→60 VU，同 data 四类任务） | staged_vus | 6 心跳并发阶梯（10→30→60 VU，同 data 四类任务） | 1 |
| 7 | 心跳真实节奏 30 分钟稳定性（200 数据×4 类任务） | vus | 7 心跳真实节奏 30 分钟稳定性（200 数据×4 类任务） | 1 |
| 8 | 成功回调按到达率放大（4 rps） | arrival_rate | 8 成功回调按到达率放大（4 rps） | 1 |
| 9 | 成功回调叠加 S3 延迟注入（200ms） | arrival_rate | 9 成功回调叠加 S3 延迟注入（200ms） | 1 |
| 10 | 切片启动集中点击（1 rps×180 次） | arrival_rate | 10 切片启动集中点击（1 rps×180 次） | 1 |
| 11 | DFMR 提交接口冲击（2 rps×90s） | request_rate | 11 DFMR 提交接口冲击（2 rps×90s） | 1 |
| 12 | 模型任务重试按到达率（3 rps×180s） | arrival_rate | 12 模型任务重试按到达率（3 rps×180s） | 1 |
| 13 | 混合-重试与在线心跳并发的锁链冲突 | mixed_arrival | 13 混合-重试与在线心跳并发的锁链冲突 | 2 |
| 14 | 混合-清洗重试到切片启动的串行门禁链 | mixed_arrival | 14 混合-清洗重试到切片启动的串行门禁链 | 3 |
| 15 | 模型处理弹窗进度轮询并发（20 VU） | vus | 15 模型处理弹窗进度轮询并发（20 VU） | 1 |
| 16 | 大 episode 规模下进度轮询（500 episodes） | vus | 16 大 episode 规模下进度轮询（500 episodes） | 1 |
| 17 | 切片数据列表 10 rps 与深翻页 | request_rate | 17 切片数据列表 10 rps 与深翻页 | 1 |
| 18 | 语义切片分组模型任务全量返回（1000 语义切片） | vus | 18 语义切片分组模型任务全量返回（1000 语义切片） | 1 |
| 19 | 模型结果查询多版本大字段（10 版本） | vus | 19 模型结果查询多版本大字段（10 版本） | 1 |
| 20 | 预览资源预签名文件数放大（300 文件） | vus | 20 预览资源预签名文件数放大（300 文件） | 1 |
| 21 | 分片合并完成（2 rps×60s，50 分片/会话） | arrival_rate | 21 分片合并完成（2 rps×60s，50 分片/会话） | 1 |
| 22 | 混合-设备接入四链（创建/本地创建/预签/上传进度） | mixed_arrival | 22 混合-设备接入四链（创建/本地创建/预签/上传进度） | 4 |
| 23 | 上传进度心跳风暴（200 数据每秒 1 次） | vus | 23 上传进度心跳风暴（200 数据每秒 1 次） | 1 |
| 24 | 混合-任务详情打开与自动AI标注开关保存 | mixed_arrival | 24 混合-任务详情打开与自动AI标注开关保存 | 2 |
| 25 | 清洗节点信息轮询 50 rps | request_rate | 25 清洗节点信息轮询 50 rps | 1 |
| 26 | 混合-审核列表与审核提交 8 rps | mixed_arrival | 26 混合-审核列表与审核提交 8 rps | 2 |
| 27 | 登录透传 Casdoor 5 rps | arrival_rate | 27 登录透传 Casdoor 5 rps | 1 |
| 28 | 混合-模型标注窗口真实负载（心跳/回调/轮询/重试） | mixed_arrival | 28 混合-模型标注窗口真实负载（心跳/回调/轮询/重试） | 4 |

## 技能发布核对

本机默认技能库同步后，六个文件均已回读并与工作树 SHA-256 比对。

```text
mtx-analyze-performance-scenarios/SKILL.md fc26e48e92cd716c028c3c1b3c8b4f8b1e9c737354e04a6c93a13874baa91aa0
mtx-analyze-performance-scenarios/references/output.schema.json 9749c338a88e7bd723c9e374d8562c3f4901d39edc0470e9bfc6c6f061f7100d
mtx-design-performance-test-plan/SKILL.md 63d29a2942052e2d23af4a87774f5faba0e235c490a53f404824d79268c658f0
mtx-design-performance-test-plan/references/output.schema.json a1ae2a8fe04f3bc0ed2ba2cc57384e210ef06ecc44ee5874e68259de99833eb4
mtx-generate-performance-test-case/SKILL.md 369df266d775c45a33be7e145111250b97c88c7918bdb8304ee564169b9e9844
mtx-generate-performance-test-case/references/output.schema.json 2feda313d2dd0aa12fb84f2756d6b49b627543489c779ccdc8dad6101297e30b
```
