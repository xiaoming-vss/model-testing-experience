# ADR 0056 需求性能候选与混合业务执行

- 状态：已接受
- 取代：—
- 被取代：—
- 日期：2026-12-14
- 关联：[生成方案](../../records/2026-12-14-performance-generation-plan.md)、[阶段采用](0025-independent-stage-adoption.md)、[串行执行](0021-performance-suite-serial-execution.md)

## 决策

Studio 在同级 perf 分组使用 perf_scenarios、perf_plans、perf_cases 三个独立候选槽。沿用冻结来源、独立采用及正式导入预览语义。控制面负责授权、校验来源、确定性负载计算和导入事务。AI Worker 产生结构化 JSON，不能修改确认状态或派发压测。三阶段的输入输出见[字段规格](../../records/2026-12-14-perf-skills/README.md)。

旧单业务用例和运行快照保留 specVersion 1.0。混合规格使用 1.1，case.load 为 mixed_arrival，含 ratePerSecond 和 durationSec。case.chains 替代顶层 steps，每项包含 scenarioId、weightPct、preAllocatedVUs、maxVUs、steps 和 dataNames。数据声明仍在 case.data，链引用分配给自己的数据名。独占文件不跨链复用。每条链只读取自己声明的数据和当次迭代变量。各链目标以业务启动数计，必须能在给定时长内按百分比精确分配。

控制面继续串行派发测试集子运行。Perf Worker 对混合用例只启动一个 k6 进程，按链生成同时开始的 constant-arrival-rate 场景。按场景保存实际业务启动、成功、失败和耗时，保持现有停止与租约边界。缺失指标不等同于零。

接口清单中的 fullPath 允许根路径 `/`，其余路径须以单个斜杠开头。控制面与 AI Worker 同步校验，禁止双斜杠开头的地址。

性能场景分析依赖材料整理和已采用的接口匹配清单。控制面按接口 ID 冻结接口库定义并校验版本，后续阶段沿用该快照。API 的接口配置提取仍用于 API 生成。Studio 展示清单版本及数量，AI Worker 从 config 读取接口定义。

## 多仓库与候选评审

性能场景使用 perfRepositoryIds 从同一份当前画像选择多个后端或全栈仓库。按发起人授权逐仓解析并冻结 bindings 与 pins，任一无法验证则停止。证据以软件仓库 ID、分支和提交定位独立源码根。UI 链仍使用单仓库字段。控制面在候选及当前内容读接口按冻结来源计算 perfReview，按接口 ID 分开统计设计关联与直接步骤，评估负载、阈值、数据、变量与鉴权缺口。此评审只读，不替代执行审批。Bearer 占位符 PERF_BEARER_TOKEN 只表示需要环境提供的变量，不提供实际值。

## 影响与上线顺序

消费方为 Studio、控制面、AI Worker 和 Perf Worker。先升级全部执行端再允许创建混合运行，旧 Worker 不识别 1.1。回退前排空在途及排队的混合运行。保留旧运行快照。后台能力与编辑器就绪后再开放生成入口。导入不自动运行。
