# API 依赖场景执行

控制面的场景集合使用原 `api_collection_run` 队列，并要求领取方声明
`api_dependency_graph/1.0`。旧 Worker 继续领取普通任务。新版 Worker
在 `claim-next` 和独立 API 领取入口声明能力。

控制面排队时保存已采用计划的请求、顺序、依赖映射、断言和 API 环境输入。
场景项 `requestTemplate` 带 `scenarioStepId` 与 `scenarioBindings`。执行器从本轮
变量上下文填值，路径参数编码为单段，查询参数交由 HTTP 客户端编码。JSON 请求体
依据目标类型写入值。响应 JSON Pointer 支持数组下标和标准转义。

场景各项按顺序执行。响应必须符合定义中的成功 HTTP 状态。提取缺失、空值、类型不符，
或状态断言失败时，后续项回报 `skipped`。请求需要的输入缺失时，执行器在发出该请求前返回错误。
每次启动均使用新变量上下文。环境秘密采用既有的执行快照加密及报告遮蔽。
状态条件在指定步骤的响应上执行一次。等待型流程需要先确认真实状态接口和可接受的终止条件。

控制面浏览器入口与 JSON 形状见[接口配置契约](../control-plane/api-interface-config-contract.md#接口依赖图与场景集合)。
