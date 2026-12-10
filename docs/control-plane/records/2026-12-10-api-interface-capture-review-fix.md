# 事项 50 阶段 1A 评审修复验收

本记录补充初版捕获验证，当前协议见 [ADR 0052](../adr/0052-api-interface-capture.md)。

## 兼容边界

- 新捕获由控制面冻结 `matchMode=interface_capture` 和 `skillName=mtx-capture-api-interfaces`，队列仅向声明 `api_interface_capture/1.0` 的 Worker 派发。旧场景任务和未标记的在途快照继续使用 `api_interface_match/1.0` 与旧技能。过渡期以旧技能名派发的捕获快照由 v1 Worker 协议处理，控制面按冻结用途发布捕获候选。
- 用实际 Worker 执行器和模拟模型构造两种回传，再执行 `b1cac634` 的严格请求和结果模型。旧模型接收新 Worker 的能力声明及其旧场景回传。新版控制面独立领取捕获任务，旧场景入口拒绝捕获回传。已发布的旧场景确认继续读回和精确重试。过渡版本写入旧入口且尚未确认的捕获候选可读取和刷新，不能用于新确认。
- 部分目录中，普通方法路径暂留人工补选。已读的全局接口 ID 和完整指定仓的唯一方法路径可以进入自动选集，候选同时返回适用的 `partial_catalog` 和 `direct_reference_unresolved` 警告。
- Studio 对接沿用 `succeeded`、非空 `candidateId`、可为空的 `interfaceIds` 和可选的 `items[].matchReason`。首次捕获的 `graph` 与 `validation` 为 `null`。无图候选按普通 API 协议验证提取回传和采用、设计回传和采用、YAML 生成回传和采用。

## 默认 Skill 发布与回读

两种清单均只有 `SKILL.md`。通过本地控制面配置签发下载地址，读取对象并逐项核对路径、长度、清单摘要和工作树文件内容。

| Skill | 对象路径 | 字节 | 文件 SHA-256 | 清单 SHA-256 |
| --- | --- | ---: | --- | --- |
| `mtx-match-api-interfaces` | `xiaoming/mtx/skills/system/mtx-match-api-interfaces/d7bff04a-bd71-4672-b12a-81fa1c575446/SKILL.md` | 6050 | `01cadeb9d764ad08ab35f4011a410719c4ad99836b73c503d1cc8a678dee444c` | `95ec9450f9b096f69b9af407ab6301b9228347ea1773bea866ac855aab75eaf2` |
| `mtx-capture-api-interfaces` | `xiaoming/mtx/skills/system/mtx-capture-api-interfaces/9eb87ae6-d9f0-4d20-b34d-42606ef14184/SKILL.md` | 1637 | `56bea02e9232884975af552291600d90c078ee87f2170117124ee744de6ebf9e` | `27949c8e4af9d9a20980ab4e98f6f8b3cfd4859bc09a66b6be9c67b94e393516` |

旧场景提示与修改前的 `b1cac634` 内容逐字一致。

## 验证

- AI Worker 全量 pytest 690 项通过、5 项跳过、0 项失败，另有 237 个子测试通过。Ruff 检查和所改 Python 路径格式检查通过。mypy 2.1.0 对 `src` 使用 Python 3.13 和 `--check-untyped-defs`，以 `ad0dc9d4` 的 100 条诊断为基线，本次 100 条，新增 0 条。
- Control Plane 全项目 Ruff、格式和 mypy 检查通过，mypy 检查 654 个源码文件。
- Control Plane 定向 pytest 用 6 个进程执行生成流程、接口匹配及报告、Skill 打包与发布、Worker 契约共 6 个测试模块，231 项通过、43 项跳过、0 项失败。根目录 `tests.test_default_skills` 通过 1 项。
- Control Plane 快速门禁执行 `pytest -q -m "not mysql and not live" -n 12 --dist loadfile`，2043 项通过、1 项跳过、0 项失败，另有 3 个子测试通过。
- Control Plane 独立临时 MySQL 库执行 `pytest -q -m mysql tests/test_generation_candidate_workflow_e2e_api.py`，43 项通过、0 项跳过、0 项失败，121 项被筛除。测试结束后清理该库。
- 根目录文档检查仍有 31 条既有路径诊断。用 `ad0dc9d4` 的归档结果对照，新增诊断 0 条。

真实模型语义命中率、延迟及正式导入待业务环境复测。
