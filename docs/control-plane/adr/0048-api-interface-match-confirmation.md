# ADR 0048 需求接口匹配与确认来源

- 状态：已接受
- 日期：2026-12-04
- 取代：—
- 被取代：—
- 关联：[ADR 0013](0013-software-repository-and-interface-library-api-generation.md)、[ADR 0014](0014-pre-release-single-baseline.md)、[ADR 0017](0017-api-design-before-generation.md)、[ADR 0024](0024-generation-candidates-current.md)

需求级辅助阶段 `api_interface_match/match` 使用 AI 阶段尝试及候选机制。控制面冻结采用材料、采用画像以及平台仓库绑定；模型只能引用本次冻结目录。直接引用必须在完整范围内唯一并可从材料验证才允许预选，语义匹配由成员确认。

专用确认事务冻结场景、动作、依赖和接口定义，采用匹配候选，并排队首次提取。确认与接口、需求仓关联和仓库绑定写入按项目、需求父资源、仓库、关联和接口的顺序加锁。现有 API 三阶段拓扑和手动接口配置继续用于手动分支。自动分支使用独立的 `api_match_confirmation` 根，选定上游确定分支。冻结范围在后续使用前重验，导入回执保留历史来源。

AI 领取使用可选能力 `api_interface_match/1.0` 和 `api_match_context/1.0`；新任务等待具有对应能力的 Worker。既有 Worker 仍可领取既有任务。控制面默认关闭匹配与自动生成派发，两个开关分别按真实 Worker 能力启用。租约扫描处理关闭后的待领取任务和超过五分钟未领取的匹配任务。阶段租约、终态回传和幂等语义沿用现有协议。

同版本旧 MySQL 库从单基线附加式准备新表、索引及可空能力列，保留旧记录和 Alembic 版本。采用和导入重新校验自动产物及对应覆盖缺口。浏览器、Worker 和生成器按[接口匹配契约](../api-interface-match-contract.md)集成。
