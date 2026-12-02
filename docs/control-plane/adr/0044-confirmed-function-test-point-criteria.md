# ADR 0044 功能测试点保存已确认的判据

- 状态：已接受
- 日期：2026-12-01
- 取代：—
- 被取代：覆盖缺口处置见 [ADR 0045](0045-clarify-before-functional-test-points.md)
- 关联：[ADR 0025](0025-independent-stage-adoption.md)、[ADR 0038](0038-plan-complete-cases-with-history.md)、[可追溯测试点生成](../../ai-worker/traceable-test-points.md)

## 决策

用户可以在测试点的「继续优化」中明确已有测试目标的条件或预期。修订结果在对应的 `testPoints` 条目保存可选的 `confirmedCriteria`，其中 `condition` 和 `expectedResult` 至少提供一项。测试点名称反映确认结果，已解决的覆盖缺口随修订移除，部分解决的缺口保留剩余疑问。

AI Worker 校验每项确认内容来自本轮优化要求原文或同一测试点原有的确认内容，并将这些依据交给独立审查。Studio 在对应测试点详情展示已确认的条件和预期。控制面随候选正文保存原字段，正常生成完整用例时冻结已采用测试点。历史用例规划与完整用例生成仅在对应目标内使用该确认内容。与已确认需求发生冲突时，按现有审查或澄清流程处理。

## 发布与验证

既有测试点在缺少该可选字段时按原格式读取。控制面、AI Worker、Studio 和默认 Skill 随同一变更发布。验证覆盖候选保存与冻结、优化校验、历史用例规划、模块用例生成和点详情展示。
