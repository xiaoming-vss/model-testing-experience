# 0055：统一工作区的独立任务读取提示

- 状态：已接受
- 日期：2026-12-13
- 取代：—
- 被取代：—
- 关联：[ADR 0054](0054-retire-api-dual-track.md)、[统一接口配置契约](../api-interface-config-contract.md)

Studio 将仓库角色与接口配置放入统一入口，两个任务仍独立运行。控制面仅扩展可选响应字段，不改变持久化、采用规则、Worker 协议或任务依赖。

overview 的 interface_config 阶段通过状态查询同批投影已采用选集内容并返回去重 interfaceCount；没有有效内容时省略。其他阶段保持原响应。

interface_config/current 返回 profileContext，只读取数据库中的角色采用槽和当前需求绑定仓库，不执行文件读取或严格来源闭合验证。无采用或内容损坏返回未采用；失效槽返回 invalidated。backendRepositories 只返回同项目当前绑定的 backend/fullstack 平台仓库 ID、显示名及角色；以远端仓库 ID 与命名空间路径匹配，不暴露内部快照或凭据。

这些字段是展示提示，不构成派发授权或采用依据。旧消费者可忽略新增字段；Studio 消费方由协调任务同步更新，字段详细语义见接口配置契约。
