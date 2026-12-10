# ADR 0052 API 接口配置先捕获接口

- 状态：已接受
- 日期：2026-12-10
- 取代：—
- 被取代：—
- 关联：[ADR 0048](0048-api-interface-match-confirmation.md)、[ADR 0049](0049-unified-api-interface-configuration.md)、[ADR 0051](0051-api-scenario-collections.md)

## 背景

统一接口配置先发布相关接口选集。旧确认依赖完整场景语义，且旧控制面按严格的 v1 结果 Schema 校验。两个流程需要分别调度，并为各自的 Worker 提供对应提示。

## 决策

- 新的自动接口配置快照携带 `matchMode=interface_capture` 和 `skillName=mtx-capture-api-interfaces`，使用独立领取能力 `api_interface_capture/1.0`。Worker 提取材料要点并分批比较接口，回传沿用 `api_interface_match_result/1.0` 并标记捕获模式。证明限于冻结原文、接口引用和目录版本。
- 控制面将捕获结果发布为可编辑的接口配置候选。命中理由按接口 ID 保存到候选内容的可选 `matchReasons` 对象，在选中接口行展示为 `matchReason`。成功的零命中也发布候选。空选集须手工补选后才能采用。新捕获保留所选基础配置已有的手工编辑和关系图。
- 自动选中行可随命中理由冻结一条已校验短摘引的引用。引用放在宽松的服务端来源快照中，指向已保存的匹配尝试与摘引 ID，沿用严格 v1 配置正文。候选和采用版本按自身快照投影可选 `matchEvidence`。新命中更新该行理由与引用，保留的自动行随基准继承，手工行和旧快照可省略该字段。
- 旧场景匹配和在途快照继续使用 `api_interface_match/1.0` 和 `mtx-match-api-interfaces`，保留场景、必要动作、依赖及 v1 回传形状。旧场景入口只接受场景匹配回传。已经发布到旧入口的捕获候选可读取和刷新，不能用于新场景确认。已确认的来源仍可精确读取和重试。
- 目录不完整时，来自材料的全局接口 ID 仍可定位已读记录。带仓库 ID 的方法路径以该仓库目录已完整为条件，无仓库 ID 的方法路径以全部冻结仓库已查询完整为条件。否则保留原文引用，发送目录和引用警告，并留给用户确认。
- 语义命中须引用业务原文。Worker 在候选比较前核对要点的摘引，缺少结构化引用的 HTTP 路由或接口 ID 不能进入语义比较。控制面发布前独立核对评估引用的摘引，拦截以字面引用作为语义证据的评估。
- 字面证据包括摘引内的路径和已知目录 ID。独立出现或明确标注为接口 ID 的 UUIDv4 即使超出可见目录，也属于字面证据。UUID 判定识别 Markdown 行内强调和代码标记，保留冻结摘引原文。业务句子里的订单等业务 UUID 可以参与语义匹配。采用某个接口仍须按其匹配方式核对证据、目录和查询完整性。

## 后果

Studio 可用 `attempt.candidateId` 打开编辑区，`succeeded` 允许候选的 `interfaceIds` 为空。捕获结果的 `interfaceConfig.items[].matchReason` 是可选的冻结命中理由。首次捕获的 `graph` 和 `validation` 为 `null`，捕获候选不返回历史按动作组织的 `matchReport`。历史 `empty` 状态及历史 `matchReport` 仍可读取。
