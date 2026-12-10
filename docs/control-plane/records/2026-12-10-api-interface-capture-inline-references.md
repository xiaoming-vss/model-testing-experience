# 事项 50 阶段 1A 句内引用与全局接口 ID 复审修复

手工创建和 OpenAPI 导入的新接口均调用 `new_id()`，由 `str(uuid4())` 生成平台全局接口 ID。更新已存在的接口时沿用原 ID。捕获依据仍限于冻结材料的逐字摘引。 [手工创建](../../../apps/control-plane/src/testing_agent/services/api_interface.py#L313) · [OpenAPI 导入](../../../apps/control-plane/src/testing_agent/services/api_interface_import.py#L348) · [ID 生成](../../../apps/control-plane/src/testing_agent/core/sid.py#L6)

Worker 和控制面各自识别句内路径及规范或紧凑形式的 UUIDv4，不依赖目标接口是否在可见目录。这些特征只用于判定字面证据。自动选入仍需结构化引用通过仓库范围、身份和版本核对。

双端回归覆盖 ``调用 `/orders`。``、与中文紧邻的路径、目录外路径，以及不在可见目录中的大小写 UUIDv4 和紧凑写法。控制面在 `failed`、`limited` 两类目录状态下拒绝漏引的语义评估，零命中仍发布可编辑候选。带斜线分隔和日期的独立业务摘引，以及可验证的仓库和 ID 锚点，仍可命中。批准的专用捕获 Skill、领取能力及旧场景隔离沿用现有契约。 [ADR 0052](../adr/0052-api-interface-capture.md)

## 默认 Skill 回读

已同步 `mtx-capture-api-interfaces`。系统清单只有 `SKILL.md`，签名下载读回 `xiaoming/mtx/skills/system/mtx-capture-api-interfaces/0d94bffd-32af-4f55-866e-32dd8fc3255c/SKILL.md`，共 1854 字节。文件路径、字节数、摘要和工作树内容一致。

- 文件 SHA-256 为 `2c757eb4b56dfea193bff475f48c85a3bfa7edfb242b982f2c9ba08012ddc0a0`。
- 清单 SHA-256 为 `69d89bab62df4b9ec11434b435b51dadc18002ec001a65a68222855883ca9b89`。

## 验证

- 捕获专项中 AI Worker 通过 12 项及 16 个子测试，Control Plane 通过 24 项。
- AI Worker 全量 pytest 692 项通过、5 项跳过、0 项失败，另有 247 个子测试通过。Ruff 和改动路径格式检查通过。mypy 以 `3d297374` 为基线，均有 100 条诊断，新增 0 条。
- Control Plane 定向 pytest 247 项通过、43 项跳过、0 项失败，覆盖生成流程、匹配与报告、默认 Skill 打包和发布、Worker 契约。全项目 Ruff、格式和 mypy 检查通过。
- Control Plane 快速门禁执行 `pytest -q -m "not mysql and not live" -n 12 --dist loadfile`，2059 项通过、1 项跳过、0 项失败，另有 3 个子测试通过。
- Control Plane 独立临时 MySQL 库生成流程回归 43 项通过、0 项跳过、0 项失败，另有 137 项被筛除。
- 根目录 `tests.test_default_skills` 通过 1 项。ADR 和链接检查通过，完整文档检查的 31 条存量路径诊断与基线一致。

真实模型命中率、延迟及正式导入待业务环境复测。
