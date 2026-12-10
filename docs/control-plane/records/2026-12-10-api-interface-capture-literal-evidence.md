# 事项 50 阶段 1A 字面证据复审修复

目录为 `failed` 或 `limited` 时，评审复现了省略结构化引用、将同一 `POST /orders` 摘引当作语义依据后自动选入接口的问题。Worker 现在要求要点提供 `references`，并在比较前核对摘引。控制面按评估引用的原文独立核对，阻断跳过 Worker 校验的回传。识别范围包含 HTTP 方法和路径、单独的路径，以及目录中已知的接口 ID。

回归覆盖无仓库限定的路由、略去引用的路由及 ID、可靠的仓库和接口 ID 锚点，以及同一材料块中的独立业务摘引。控制面仍发布可编辑的零命中候选。对收到的无效语义评估沿用 `direct_reference_unresolved`，目录不完整时也保留 `partial_catalog`。捕获和旧场景匹配沿用各自的能力、Skill 和回传契约。 [ADR 0052](../adr/0052-api-interface-capture.md)

## 默认 Skill 回读

已同步 `mtx-capture-api-interfaces`，清单成员为 `SKILL.md`。签名下载回读的对象路径为 `xiaoming/mtx/skills/system/mtx-capture-api-interfaces/e00c39f6-ceb1-40d1-a2f0-9c20850f89c0/SKILL.md`，共 1680 字节。

- 文件 SHA-256 为 `35168dfa64c67530deeb7082d9adabe94788dae1008b1f8d675c676671ea6189`。
- 清单 SHA-256 为 `ec58c85cfceb23014b3943668fdff727d5402f0b61685f6e60ecb518c02d5a43`。

## 验证

- AI Worker 全量 pytest 692 项通过、5 项跳过、0 项失败，另有 241 个子测试通过。Ruff 检查和改动路径格式检查通过。mypy 以 `26b3aad1` 为基线，诊断均为 100 条，新增 0 条。
- Control Plane 定向 pytest 239 项通过、43 项跳过、0 项失败。范围覆盖生成链路、接口匹配及报告、默认 Skill 打包与发布、Worker 契约。全项目 Ruff、格式和 mypy 检查通过。
- Control Plane 快速门禁执行 `pytest -q -m "not mysql and not live" -n 12 --dist loadfile`，2051 项通过、1 项跳过、0 项失败，另有 3 个子测试通过。
- Control Plane 在独立临时 MySQL 库运行生成流程回归，43 项通过、0 项跳过、0 项失败，129 项被筛除。
- 根目录 `tests.test_default_skills` 通过 1 项。ADR 和链接检查通过。完整文档检查的 31 条路径诊断与 `26b3aad1` 一致，新增 0 条。

真实模型命中率、延迟及正式导入待业务环境复测。
