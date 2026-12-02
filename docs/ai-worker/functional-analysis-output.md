# 功能测试需求分析产物

功能测试生成链的需求分析供人工审核，并作为同一份内容传递给测试点和完整用例生成；不生成单独的下游摘要。

范围分析集中提出会改变本期验收的问题，并保留用户已经明确的范围决定。测试点生成采用同一份需求和分析，只为可判定的目标生成测试点。审查与修订规则见 [可追溯测试点生成](traceable-test-points.md)。

新规则格式保留 `ruleId`、`category`、`name`、`confirmationStatus`、`applicableObject`、`preconditions`、`trigger`、`expectedBehavior`、`sourceReferences` 和 `relatedQuestionIds`。业务预期、禁止或跳过要求，以及有依据且有独立价值的观察和判定信息均由 `expectedBehavior` 承接。缺少业务预期、操作路径、观察证据或判定标准时，使用现有 `openQuestions` 表达，不因缺少检查方法推定业务预期未知。

旧规则中的 `prohibitedOrSkippedBehavior` 和 `observableOutcome` 继续兼容读取和展示；新格式不包含这两个字段。历史内容不迁移，已有字段及其语义不被重新解释。顶层五字段及其余引用、状态和类型约束不变，Worker 逐条校验规则并保留实际格式。结构化需求中的证据 ID 仅在当前输入内可唯一定位时可作为简短来源引用。

技能由控制面默认技能库维护，Worker 在每次执行时按阶段获取；修改本地源码或本文不会自动更新已发布技能。前后端契约与技能需要协调发布：先部署兼容新旧规则的 Worker 和 Studio，再切换默认技能。旧 Worker 无法校验新格式，切换技能前应确认执行该任务的 Worker 均已更新。
