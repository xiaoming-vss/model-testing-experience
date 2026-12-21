# ADR 0087 完整用例审核超时保留草稿

- 状态：已接受
- 日期：2026-12-21
- 消费方：控制面、AI Worker、Studio
- 取代：—
- 被取代：—
- 关联：[独立审核](0086-functional-skill-review.md)、[争议点隔离](0085-functional-point-clarifications.md)、[生成与恢复](../../ai-worker/module-case-generation.md)

## 决策

完整用例生成按通过结构与目标检查的批次保留正文。正文生成、独立审核或局部修订遇到连接中断、超时且不能自动恢复时，Worker 通过失败回执的 resultYaml 携带版本 1 的草稿，resultSummaryJson 只加 reviewDraft 布尔标记。控制面在同一租约和事务下校验草稿并将其保存在失败尝试的 output_content，output_format 为 review_draft。不创建候选、不修改已采用版本，不开放采用、导入或向下游传递。未完成的单个批次、普通校验失败、取消和丢失租约不发布草稿。

## 继续审核

失败阶段提供 reviewDraftAvailable 和 failureRunId。仅原发起人拥有当前项目执行权限时可从 GET `/v1/requirements/{requirement_id}/generation/function/stages/detailed_cases/review-drafts/{attempt_id}` 读取正文和原始生成参数。Studio 只读显示草稿，沿用原来源和连接，通过 candidate-run 的 resumeReviewId 指向失败尝试，用新 requestId 保持派发幂等。正文来自服务端记录，拒绝客户端配置注入。重新解析上游、核对权限、模型连接、生成模式、配置、来源和依据摘要后，控制面将草稿传给 Worker。依据变化需重新生成。

partial 为 true 的草稿仅包含校验完整的批次，继续时先补齐缺少的目标。完整草稿直接继续审核。继续审核由新尝试承载，恢复正文编号、待确认点和冻结目标，重新独立审核。只有目标内容或来源发生变化的部分需要补写；业务疑问单独记录，其他问题按受影响目标定向修订。每次审核仍执行现有的全局关系和最终结构校验。审核通过生成候选，人工采用流程不变。

## 发布

先部署控制面，再部署 Worker 和 Studio。使用现有尝试存储，不迁移数据库。旧失败没有可恢复正文。回滚时停止派发继续审核任务，待队列完成再回滚，避免旧 Worker 误将继续审核当作新生成。
