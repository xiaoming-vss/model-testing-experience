# ADR 0052 API 接口配置先捕获接口

- 状态：已接受
- 日期：2026-12-10
- 关联：[ADR 0048](0048-api-interface-match-confirmation.md)、[ADR 0049](0049-unified-api-interface-configuration.md)、[ADR 0051](0051-api-scenario-collections.md)

## 决策

- 新的自动接口配置快照携带 `matchMode=interface_capture`。AI Worker 对新旧快照都执行材料要点提取和分批接口相关性比较，回传沿用 `api_interface_match_result/1.0` 并标记该模式。证明限于冻结原文、接口引用和目录版本。
- 控制面将捕获结果发布为可编辑的接口配置候选。命中理由按接口 ID 保存到候选内容的可选 `matchReasons` 对象，在选中接口行展示为 `matchReason`。成功的零命中也发布候选。空选集须手工补选后才能采用。新捕获保留所选基础配置已有的手工编辑和关系图。
- 未标记捕获模式的历史回传继续按原规则读取。旧确认、已发布的匹配和关系图、手工图编辑及普通 API 用例生成仍使用各自的原有契约。

## 对接

Studio 可用 `attempt.candidateId` 打开编辑区，`succeeded` 允许候选的 `interfaceIds` 为空。捕获结果的 `interfaceConfig.items[].matchReason` 是可选的冻结命中理由。首次捕获的 `graph` 和 `validation` 为 `null`，捕获候选不返回历史按动作组织的 `matchReport`。历史 `empty` 状态及历史 `matchReport` 仍可读取。
