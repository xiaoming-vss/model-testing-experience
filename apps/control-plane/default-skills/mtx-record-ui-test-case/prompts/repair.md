# phase=repair

核对 failure.failedStepOrder、errorMessage、stepResults 的实际值、failedStep 和原预期。仅返回一处同语义修复。
- 定位不唯一或失效时返回 {"locatorType":"test_id","locatorValue":"原目标的唯一标识"}。
- 等待不足时返回 {"timeoutMs":8000} 延长可见性等待，或 {"waitMs":500} 在失败步骤前短暂等待。
- 证据不足时返回 {"block":"locator_ambiguous","reason":"无法确认唯一目标"}。不得改变目标、操作、比较方式或期望值。怀疑产品缺陷时保留所有原断言，严禁通过删除或弱化断言消除失败。
