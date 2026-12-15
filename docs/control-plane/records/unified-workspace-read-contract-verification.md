# 统一工作区读取契约验证

日期：2026-12-13。仅修改 control-plane 与其文档；不涉及数据库、Worker、默认技能、暂存或提交。

契约与决策见 [接口配置契约](../api-interface-config-contract.md) 和 [ADR 0055](../adr/0055-unified-workspace-read-hints.md)。interfaceCount 仅在接口配置的采用内容可解析时返回，按接口 ID 去重。profileContext 是只读展示提示；无角色或损坏内容返回未采用，失效槽返回 invalidated，列表仅含当前需求同项目绑定的 backend/fullstack 平台仓库安全字段。interface_extract 的 pending_upstream 提示“所需阶段尚未采用内容”没有旧入口引用，保留原文和错误码。

以下命令在 apps/control-plane 执行：

```sh
uv run --locked --extra dev pytest tests/test_generation_chain.py tests/test_generation_chain_api.py tests/test_generation_candidate_api.py tests/test_api_interface_config_report.py -q
```

输出：28 passed, 3 warnings in 15.97s。警告来自 ldap3/pyasn1 和 Starlette TestClient 的依赖弃用。

```sh
uv run --locked --extra dev pytest tests/test_unified_workspace_reads.py -q
```

输出：9 passed in 2.03s。新增测试以模拟数据库读取验证展示投影，不替代真实 MySQL 验收。

对下列全部修改 Python 文件运行 ruff check、ruff format --check；对六个 src 文件运行 mypy --python-version 3.12 --check-untyped-defs，均使用 uv run --locked --extra dev 前缀：

- src/testing_agent/repositories/config_profile_context.py
- src/testing_agent/repositories/generation_candidate_view.py
- src/testing_agent/services/api_interface_config.py
- src/testing_agent/services/stage_storage/chain_view.py
- src/testing_agent/schemas/api_interface_config.py
- src/testing_agent/schemas/generation_chain.py
- tests/test_unified_workspace_reads.py

输出分别为 All checks passed!、7 files already formatted、Success: no issues found in 6 source files。

```sh
uv run --locked --extra dev python scripts/check.py --fast
```

最终退出码 0，输出：

```text
Running: ruff check src tests scripts
All checks passed!
Running: ruff format --check src tests scripts
993 files already formatted
Running: mypy --python-version 3.12 --check-untyped-defs src/testing_agent
Success: no issues found in 662 source files
Running: pytest -n auto --dist loadfile -m not mysql and not live tests -q -rs
SKIPPED [1] tests/test_realtime_stop_and_queue.py:552: Set REALTIME_TEST_S3_ENDPOINT to an isolated disposable S3 endpoint
2142 passed, 1 skipped, 179 warnings, 3 subtests passed in 600.28s (0:10:00)
```

警告包括现有依赖弃用、模型类测试收集警告及 LDAP 测试短 JWT 密钥警告。fast 检查启动时新增参数化测试尚未追加完成，新增 9 项已通过单独定向执行。额外重复启动的下列定向运行在 62% 后主动中断，因为全量 fast 已包含相同文件；该次运行不计为通过，输出 KeyboardInterrupt，清理时出现 KeyError，不影响独立运行的 fast 检查结果：

```sh
uv run --locked --extra dev pytest tests/test_generation_candidate_workflow_e2e_api.py tests/test_direct_stage_chain_flow.py tests/test_generation_dispatch_application.py -q
```

未执行真实 MySQL、文件存储和 Worker 运行时验收。git diff --check -- apps/control-plane docs/control-plane 无输出，退出码 0。
