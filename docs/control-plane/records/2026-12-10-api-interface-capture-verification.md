# 事项 50 阶段 1A 接口捕获验证

## 契约

- 控制面与 AI Worker 沿用 `api_interface_match/1.0` 能力和 v1 输入、结果版本。新快照和新结果携带 `matchMode: interface_capture`。Worker 可处理缺省该字段及携带旧 `scenarioGraph` 的在途快照。旧结果仍可按原载荷读取。
- 初次捕获完成时，`attempt.status` 为 `succeeded`，`attempt.candidateId` 可用于打开编辑区。选集可为空，允许手工补选，采用守卫仍返回 `empty_interface_selection`。旧尝试可保留 `empty` 和空 ID。
- `interfaceConfig.items[].matchReason` 为可选的冻结命中理由，采用与继续生成仍沿用现有接口。初次捕获的 `graph`、`validation` 为 `null`。重匹配保留基础配置的图。历史图候选及其 `matchReport` 继续只读回放，旧确认及普通三阶段仍使用既有来源。

## 默认 Skill 发布证据

- 同步的默认技能为 `mtx-match-api-interfaces`，清单成员为 `SKILL.md`。本地控制面数据库的 Alembic 版本为 `20261103_0001`。
- 通过签名下载读回 `xiaoming/mtx/skills/system/mtx-match-api-interfaces/5abab3d7-edeb-4eee-b8a0-19bce76cce2f/SKILL.md`，共 1 个文件与 1635 字节。对象、清单及工作树的 SHA-256 均为 `2f70b5f46352e9b85f61229fa043037982d4e75020515c5e7ff792cc5ebb14fa`。
- 发布清单 SHA-256 为 `604f6540f7409261b822e845604f01205387bd1f9bb58a5fa6ef99fc0bee81db`。

## 验证

- AI Worker 全量 pytest 667 项通过、5 项跳过、0 项失败，另有 198 个子测试通过。Ruff 检查和改动文件格式检查通过。mypy 2.1.0 对 `src` 使用 Python 3.13 和 `--check-untyped-defs`，基线 101 条诊断，本分支 100 条，新增 0 条。
- 控制面全项目 Ruff、格式和 mypy 检查通过，mypy 检查 654 个源码文件。打包检查入口包含 `test_bundled_default_skills_are_publishable`，根目录 `tests.test_default_skills` 通过 1 项。
- 控制面定向 pytest 执行 `test_generation_candidate_workflow_e2e_api.py`、`test_api_interface_match_alignment.py`、`test_api_interface_config_report.py`、`test_project_skill_space.py`、`test_skill_publication.py` 和 `test_worker_contract.py`，224 项通过、43 项跳过、0 项失败。
- 控制面快速门禁执行 `pytest -q -m "not mysql and not live" -n 12 --dist loadfile`，2036 项通过、1 项跳过、0 项失败，另有 3 个子测试通过。
- 控制面使用独立临时 MySQL 库执行 `pytest -q -m mysql tests/test_generation_candidate_workflow_e2e_api.py`，43 项通过、0 项跳过、0 项失败，114 项被筛除。测试结束后清理该库。
- 使用真实 Worker 执行器及结果序列化，配合模拟模型生成回传。控制面使用该回传及原始冻结快照完成校验，得到 1 条带理由的捕获。

真实模型的语义命中率和运行耗时待使用业务需求复测。
