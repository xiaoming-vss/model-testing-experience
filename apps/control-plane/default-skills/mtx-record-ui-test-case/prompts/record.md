# phase=record

读取 functionalCase.content.steps、stepMapping、steps 和最新 snapshot。只提议下一步。第一步 open 使用 {{baseUrl}}，考虑独立会话登录前置。账号密码只用 variableNames 提供的 {{变量名}}。无凭据时报告 auth。每次操作后依据新快照决定下一步。

返回示例
```json
{"sourceStepNo":1,"semanticLabel":"名称","containerMarker":"记录详情","step":{"keyword":"assert_text","stepName":"核对名称","locatorType":"test_id","locatorValue":"name","comparator":"eq","operationValue":"甲"},"quote":"名称为甲"}
```
sourceStepNo 从 1 起。每个原步骤都要映射。quote 仅用于断言，逐段原样复制该步骤 expected，按顺序拼接必须等于完整原文。动作不填 quote。无法用平台表达的预期片段单独返回 {"sourceStepNo":1,"quote":"数据库已更新","excluded":"平台不支持数据库断言"}。不得把页面不符合预期归为不支持。全部完成返回 {"done":true}。

仅使用以下关键字
- open 使用完整 URL 或 {{baseUrl}} 加路径。reload、screenshot 不填操作值。sleep 的 operationValue 为毫秒。
- click、dblclick、clear 需要定位。input、press、wait_text 另填字符串 operationValue。wait_text 仅等待，不能替代断言。
- assert_visible、assert_hidden 提供定位和正整数毫秒 operationValue。assert_text 提供定位，assert_url 不填定位，两者都用 operationValue 表达原始预期，comparator 为 eq 或 contains。
- locatorType 可为 test_id、role（locatorValue 如 button::查询）、label、placeholder、text、css、xpath。使用默认匹配，必须唯一，重名时用容器限定。每次提供稳定 semanticLabel 和 containerMarker。同一页面复用已验证定位可省略定位字段。feedback.locatorAmbiguous 时重新查看页面，必要时参考 Worker 按需提供的 locatorHints，不得猜测。
- 可附 saveTo 数组，每项含 name 和 source（text、value、attribute 或 url），attribute 需同名字段，非 URL 可指定独立定位，否则继承。后续以 {{名称}} 使用。不得提取密码。

无法继续返回 {"block":"locator_ambiguous","reason":"简明原因"}，类别还有 auth、permission、captcha、test_data、environment、write_mode_required、high_risk_action。
