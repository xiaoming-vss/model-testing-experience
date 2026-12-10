# 事项 50 阶段 1A 命中原文交接

Studio 已确认的接口捕获 Demo 提供「命中理由（点开原文）」。交接时已有的候选详情和当前配置提供 `matchReason` 摘要，匹配 `attempts` 只提供尝试状态与候选标识。捕获结果省略旧 `matchReport`，旧匹配读取入口不返回统一配置捕获的结果。这些接口无法为纯捕获的每个选中接口提供准确的冻结摘引。

控制面的候选详情和当前配置现在可在 `interfaceConfig.items[].matchEvidence` 返回 `{sourceBlockId, locator, quote}`。显式命中使用已证实的引用原文，语义命中使用生成该行理由的评估引用。每行最多保存一条不超过 800 字符的逐字摘引；定位器取自冻结来源块。没有符合条件的摘引时仍显示现有 `matchReason`。 [接口契约](../api-interface-config-contract.md) · [ADR 0052](../adr/0052-api-interface-capture.md)

## 响应字段兼容核对

- 生产方沿用 `ConfigCurrent`、`ConfigDetail` 和需求项目读权限。新增字段可省略，`ConfigAttempt`、写入回执、权限和错误状态沿用原契约。
- Studio 的当前及候选详情读取共用 `interfaceConfig.api.ts`，沿用现有读取接口。交接后可在字段存在时展开引文，缺省时显示原有摘要。前端正式接入在 Studio 任务验证。
- Worker 仍提交既有匹配结果，控制面从已验证的结果投影字段。候选基准保存在控制面，Worker 快照仍去掉 `apiInterfaceConfigRun`。普通 API 用例生成、历史导入和旧 `matchReport` 沿用原契约。
- 摘引按接口 ID 写入已有候选 JSON 字段，无迁移。存量 JSON 缺省为空；旧候选不回填。已采用和历史版本各按其快照读取。旧版控制面严格解析候选 JSON，因此读取带新字段的新候选需要本次更新。

## 验证

- 修复前，两项 SQLite 端到端检查因缺少 `matchEvidence` 失败。修复后，SQLite 专项通过 4 项，含评估与引文对应、超长原文跳过、重匹配、手工行、授权、历史回放及无图采用续跑。
- Control Plane 定向 pytest 通过 296 项、跳过 44 项、失败 0 项，覆盖候选、HTTP 契约、Worker 契约和授权。
- Control Plane 快速套件通过 2084 项、跳过 1 项、失败 0 项，另有 3 个子测试通过。命令为 `pytest -q -m "not mysql and not live" -n 12 --dist loadfile`。
- Control Plane 一次性 MySQL 生成候选回归通过 44 项、跳过 0 项、失败 0 项，按标记排除 162 项。
- Control Plane 全项目 Ruff、格式及 mypy 通过。根目录默认 Skill 测试通过 1 项。
- AI Worker 全量 pytest 通过 693 项、跳过 5 项、失败 0 项，另有 271 个子测试通过。
- ADR 链接检查通过。完整文档检查与基线均有 31 条路径诊断，新增 0 条。
