# 事项 50 阶段 1A 业务 UUID 复审修复

原实现把任何 UUIDv4 都当作接口字面证据。复审样例「查询订单 550e8400-e29b-41d4-a716-446655440000 的退款记录」在 `failed`、`limited` 和 `complete` 三种目录状态下复现。Worker 跳过候选比较，控制面发布空选集。

现在 Worker 与控制面分别按摘引上下文区分业务 UUID、独立字面 UUID、带接口标记的 UUID 和已知目录 ID。句内路径继续按字面证据处理。已标记或独立出现的不可见接口 UUID 仍需结构化引用，控制面拒绝以其充当语义证据的回传。业务 UUID 随独立业务摘引进入正常语义匹配。三种目录状态的正向用例和上述反向用例均通过。 [ADR 0052](../adr/0052-api-interface-capture.md)

## 默认 Skill 回读

已同步 `mtx-capture-api-interfaces`。清单成员为 `SKILL.md`，签名下载读回对象 `xiaoming/mtx/skills/system/mtx-capture-api-interfaces/c3c96c5a-3be4-42f8-b883-e806cee95b29/SKILL.md`，共 1930 字节。相对路径、字节数、内容和清单摘要与工作树一致。

- 文件 SHA-256 为 `350ab853b2a83fe349a42d64309dbaec9fae14f366dda34f2677252882789a09`。
- 清单 SHA-256 为 `40c0689a5b98fd8ff0a3f392e243f0cb2640b0d588cbd7402d9150a2dcfa9888`。

## 验证

- 修复前，三种目录状态的业务 UUID 回归在两端均失败。修复后，捕获专项中 AI Worker 通过 13 项及 22 个子测试，Control Plane 通过 29 项。
- AI Worker 全量 pytest 693 项通过、5 项跳过、0 项失败，另有 253 个子测试通过。全项目 Ruff 和改动路径格式检查通过。mypy 与 `3e1c7668` 基线各有 100 条诊断，新增 0 条。
- Control Plane 定向 pytest 252 项通过、43 项跳过、0 项失败。无图采用回归通过 `interface_extract`、`api_design`、`generate` 候选生成与采用，使用模拟 Worker 回传。全项目 Ruff、格式和 mypy 检查通过。
- Control Plane 快速门禁 `pytest -q -m "not mysql and not live" -n 12 --dist loadfile` 通过 2064 项、跳过 1 项、失败 0 项，另有 3 个子测试通过。
- Control Plane 生成候选的一次性 MySQL 回归 43 项通过、0 项跳过、0 项失败，按标记排除 142 项。
- 根目录默认 Skill 测试通过 1 项，ADR 链接检查通过。完整文档检查与基线均有 31 条路径诊断，新增 0 条。

真实模型命中率、延迟及正式导入待业务环境复测。

## Markdown 接口标签复审修复

复审样例 `查询退款时使用 **接口 ID**：550e8400-e29b-41d4-a716-446655440000。` 在三种目录状态均曾进入语义匹配。Worker 和控制面现在仅在 UUID 分类时归一化行内强调和代码标记，识别分段代码、强调中的代码、全角空格、半角与全角冒号，保留冻结材料及摘引的逐字证据。结构化引用遗漏时，Worker 跳过这些摘引的语义比较，控制面拦截对应评估，沿用 `direct_reference_unresolved`。普通及带格式的订单 UUID 仍可参与业务语义匹配。

两端 12 项字面证据常量和判定函数的语法树一致。相同格式矩阵分别覆盖 `failed`、`limited`、`complete`，包括加粗、分段代码、嵌套标记、英文下划线强调和后置接口标签。默认捕获 Skill 沿用已发布版本。

- AI Worker 捕获专项 13 项通过、0 项跳过、0 项失败，另有 40 个子测试通过。全量 pytest 693 项通过、5 项跳过、0 项失败，另有 271 个子测试通过。全项目 Ruff 和改动路径格式检查通过，mypy 与 `43ac622a` 基线各有 100 条诊断，新增 0 条。
- Control Plane 捕获专项 46 项通过、1 项跳过、0 项失败。定向 pytest 270 项通过、43 项跳过、0 项失败。无图采用通过模拟 Worker 回传验证接口提取、用例设计、用例生成及生成候选采用。全项目 Ruff、格式和 mypy 检查通过。
- Control Plane 快速门禁 `pytest -q -m "not mysql and not live" -n 12 --dist loadfile` 通过 2082 项、跳过 1 项、失败 0 项，另有 3 个子测试通过。
- Control Plane 生成候选的一次性 MySQL 回归 43 项通过、0 项跳过、0 项失败，按标记排除 160 项。
- 根目录默认 Skill 测试通过 1 项，ADR 链接检查通过。完整文档检查与基线均有 31 条路径诊断，新增 0 条。
