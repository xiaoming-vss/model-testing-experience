# 功能候选跨阶段回归与技能清单

- 日期：2026-12-21
- 状态：自动化回归与默认技能真实 S3 同步回读已完成，待重启本地 AI Worker 并执行真实环境验收
- 负责人：平台维护团队
- 来源：分支 `xiaoming-vss/func-skills-traceability`，比较基线 `dev` 的 `8893455f`，前三阶段提交 `1521c387`、`e3603a67`、`3975c720`
- 关联：[排查与整改对照](2026-12-21-functional-skills-and-traceability.md)、[引用保护](../control-plane/adr/0090-candidate-references-and-revisions.md)、[编辑证据](../control-plane/adr/0091-functional-edit-evidence.md)、[修订及版本差异](../control-plane/adr/0092-functional-revision-and-upstream-drift.md)

## 关键回归

| 场景 | 已核对的行为 |
|---|---|
| [测试点编辑](../../apps/control-plane/tests/test_traceable_test_points.py) | 禁止整份清空和判据消失。最后一个点只有在所有判据明确排除时才可删除。同编号改义会清除旧确认、标记复核并保留无关意见。 |
| [完整用例编辑](../../apps/control-plane/tests/test_functional_evidence_edits.py) | 有无稳定 ID 的步骤均覆盖插入、重排和删除。含正式用例复用与无历史规划两种输入均拒绝悬空意见和夹带无效来源，清理后共享证据保留、独占条件排除。 |
| [候选处置](../../apps/control-plane/tests/test_generation_candidate_api.py) | 采用、下游、修订父版本和 pending、claimed、running 尝试均保护引用。删除引用方或取消在途尝试后可清理旧候选。 |
| [采用、图谱和预览](../../apps/control-plane/tests/test_generation_candidate_workflow_e2e_api.py#L1000) | 同一工作流中编辑步骤、删除用例、重绑并回读，确认证据有稳定 ID、无临时标记。采用并生成图谱后切换和清空上游，旧下游只新增差异提示，仍返回同一图谱、快照与预览来源摘要，预览不写正式库。清理旧下游后可删除原测试点版本。 |
| [材料依据](../../apps/ai-worker/tests/unit/tasks/functional_case_generate/test_coverage_reconciliation.py)与[修订输入](../../apps/ai-worker/tests/unit/tasks/functional_case_generate/test_revision.py) | 混合材料原文保留，待确认内容不能虚报覆盖。“本轮询”不会提权。范围、测试点、完整用例以及[材料整理](../../apps/ai-worker/tests/unit/tasks/requirement_analysis/test_material_stage.py)、[历史关联](../../apps/ai-worker/tests/unit/tasks/requirement_analysis/test_executor.py)、[历史核验](../../apps/ai-worker/tests/unit/tasks/requirement_analysis/test_history_verification.py)校验指令去重和附件。 |
| [测试点修订](../../apps/ai-worker/tests/unit/tasks/functional_case_generate/test_chain.py)与[用例复核](../../apps/ai-worker/tests/unit/tasks/functional_case_generate/test_revision_review.py) | 明确排除按版本保留，指定编号可恢复。只变更步骤绑定也触发定向复核，未改模块和跨模块意见保留。 |
| [工作台](../../apps/studio/src/features/ai-testing/components/CandidateStageWorkspace.test.tsx)与[答复模板](../../apps/studio/src/features/ai-testing/utils/functionalRevision.test.ts) | 引用提示阻止拒绝和删除，漂移入口预选最新上游，确认前不发起生成。答复不附加业务约束。 |
| [删点](../../apps/studio/src/features/ai-testing/components/TraceablePointsView.test.tsx)、[删用例](../../apps/studio/src/features/ai-testing/components/GeneratedCasesReviewView.test.tsx)与[步骤编辑](../../apps/studio/src/features/ai-testing/components/FunctionalDraftControls.test.tsx) | 预览删除影响并维护共享和独占关联。存量步骤分配 ID 后可前插、移动、添加、删除，实际选择下拉选项后写入新绑定。 |

控制面使用隔离测试数据。工作流测试以 HTTP 调用候选接口，模拟 Worker 完成回执，并用仓储的令牌校验操作清空采用槽。模型调用和网页测试分别使用模拟响应与 jsdom。

## 自动化检查

在[命令矩阵](../commands.md)规定的项目目录运行。所有源文件、测试及文档均未引入数据库迁移。

- 控制面执行 `PYTEST_XDIST_AUTO_NUM_WORKERS=10 uv run --locked --extra dev python scripts/check.py`。脚本运行 `ruff check src tests scripts`、`ruff format --check src tests scripts`、`mypy --python-version 3.12 --check-untyped-defs src/testing_agent`、`pytest -n auto --dist loadfile tests -q -rs`。静态检查通过，格式检查覆盖 1111 个文件，mypy 覆盖 767 个源文件。2307 项测试和 3 项子测试通过，298 项跳过（285 项隔离 MySQL、12 项本地存储、1 项隔离 S3），80 条警告。
- AI Worker 执行 `uv run --locked --group dev ruff check .`、`uv run --locked --group dev ruff format --check` 加分支变更的 32 个 Python 文件、`uv run --locked --group dev python -m unittest discover -s tests -v`。静态检查通过，860 项通过，3 项真实 Pi 测试和 2 项专用签名下载会话测试跳过。项目未配置 mypy。
- Studio 执行 `npm run verify`，含类型、Lint、预算、主题、CSS、边界、Tailwind、构建和 Vitest。242 个测试文件共 1434 项全部通过。jsdom 输出一条 CSS 解析警告，真实浏览器布局仍需验收。

## 技能发布状态

合并到 `dev`（`4c4ee022`）并确认本地 AI 任务队列无 `pending`/`claimed`/`running` 任务后，已在主仓库 `apps/control-plane` 使用启用了真实 S3 的本地配置执行 `uv run --locked python -m testing_agent.cli.skills default-skills`（共同步 28 个默认技能）。随后对本次发生变更的 5 个默认技能、共 61 个文件逐项从真实 S3 下载字节并核对相对路径、文件大小、数据库 manifest 摘要与工作树 SHA-256，全部一致（`ALL_OK: 5 skills, 61 files verified from real S3`）。本地正在运行的 `mtx-ai-worker` 进程需重启以加载合入后的新代码，随后可开展真实环境运行验收。

以下是 `git diff --name-only 8893455f..4c4ee022 -- apps/control-plane/default-skills/` 列出的 5 个技能、8 个变更文件的工作树与 S3 回读 SHA-256 摘要（路径相对于仓库根目录）：

| 文件 | 工作树 SHA-256 |
|---|---|
| [apps/control-plane/default-skills/mtx-analyze-functional-requirements/SKILL.md](../../apps/control-plane/default-skills/mtx-analyze-functional-requirements/SKILL.md) | `8a62266b89e8452255d835b64ee2f50d4ec5019941f53bd7337655090d746497` |
| [apps/control-plane/default-skills/mtx-generate-solution-test-cases/SKILL.md](../../apps/control-plane/default-skills/mtx-generate-solution-test-cases/SKILL.md) | `b2b0bb0fc60acdfcaff8be31124211bb05152b43b6123abb208fd1cf0fa7668d` |
| [apps/control-plane/default-skills/mtx-generate-solution-test-cases/references/output.schema.json](../../apps/control-plane/default-skills/mtx-generate-solution-test-cases/references/output.schema.json) | `e966d059a52b834f6f2bf044fd6baa5f09d7c2be187ae7bf9af109add0045bd9` |
| [apps/control-plane/default-skills/mtx-generate-traceable-test-points/SKILL.md](../../apps/control-plane/default-skills/mtx-generate-traceable-test-points/SKILL.md) | `15ad8d9ce341454692539882912355f54701c9bded56c79207cbd831a1a4ddf7` |
| [apps/control-plane/default-skills/mtx-generate-traceable-test-points/references/coverage-inventory.md](../../apps/control-plane/default-skills/mtx-generate-traceable-test-points/references/coverage-inventory.md) | `2a7f7b8e45850613879a4365efcc324df5dc7a92e3b62581c79fa9c0cfaf3a3e` |
| [apps/control-plane/default-skills/mtx-generate-traceable-test-points/references/output.schema.json](../../apps/control-plane/default-skills/mtx-generate-traceable-test-points/references/output.schema.json) | `f7b46252c68640acbba41f66e63a7908cec84b4bf7b0970f62c7e7feba156c5b` |
| [apps/control-plane/default-skills/mtx-organize-requirement-material/SKILL.md](../../apps/control-plane/default-skills/mtx-organize-requirement-material/SKILL.md) | `ecf48de7089646c23e0619ab05b8c9194ddc83a6d97da88bacb83422e17c3797` |
| [apps/control-plane/default-skills/mtx-verify-historical-test-cases/SKILL.md](../../apps/control-plane/default-skills/mtx-verify-historical-test-cases/SKILL.md) | `7eae25ea4306c27fb2604925e88e1dd1f879291ce0faf627816acdae50a87efb` |

## 外部验收

1. 重启本地 `mtx-ai-worker`（及按需重启控制面）以加载 `dev` 新代码，并基于已同步校验的默认技能开展本地运行验收。
2. 使用可丢弃的空 MySQL 测试库验证并发采用、派发、回写和处置期间的事务锁及回滚。使用隔离存储执行真实文件读写与签名下载中断恢复。
3. 在真实浏览器核对宽窄屏和浅深色下的漂移提示、生成确认、删除预览、步骤重绑与保存后回读。
4. 使用已发布技能和真实模型核验混合依据、排除恢复、定向复核的结论与成本，并执行 Pi 工具、子任务和恢复冒烟。
