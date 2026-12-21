# 输出前自查

1. 逐对象和 entries 核对本组范围，区分入口、前提、例外、端点和观察时机。公共组删除单对象重复项。
2. 逐条反问“只有这个结果出错能否发现”。拆开多个独立结果，删除操作脚本，复查负向要求的适用位置和同名例外。对照[审查规则](../references/design-audit.md)排查无依据预期。
3. 对照 2.0 schema 核对 title、entry、precondition、basis、非空 assertions 和六类引用。核验 tp-N.aM 归属、唯一性与材料子集，排除与待复核互斥。修订保留未变身份和适用确认。
4. 修正后只交付 self_review_only 候选，不附自查报告。
