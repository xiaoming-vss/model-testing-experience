# 性能生成与混合运行验证

- 日期：2026-12-14
- 状态：自动化验证与本地技能库同步完成，真实平台验收待完成
- 负责人：平台维护团队
- 来源：[开发计划](2026-12-14-performance-generation-plan.md)、[技能样例](2026-12-14-perf-skills/README.md)
- 关联：[ADR 0056](../control-plane/adr/0056-performance-generation-and-mixed-runs.md)、[项目检查入口](../commands.md)

## 结论

控制面接收模拟 Worker 回传，经过三阶段候选、采用、预览和两次相同请求导入后，目标集仅一条新增用例。项目测试数据按不可变版本绑定，文件内容的列名、行数和实际模板引用由 Worker 下载后在编译阶段校验。混合运行以同一进程执行，数据文件按业务链分别分配。场景分析一次可选一个后端或全栈仓库，也可以不选源码。模型不确认验收阈值。

将示例 5、6 的内容交给控制面的 assemble_cases，再由独立 Perf Worker 的 RunSpec 与 compile_run_spec 离线编译。单业务生成 1 VU、60 秒的两步计划。混合生成每秒 7、3 次两条业务链，60 秒各计划启动 420 和 180 次。另用本机 k6 对回环模拟 HTTP 服务运行短时双链测试，验证 2 秒内的分数速率表示、分链计划量、成功与失败记录。该测试不代表业务性能结论。

## 执行记录

- 控制面在锁定 dev 环境执行 `python scripts/check.py --static-only`、定向 pytest 和架构分层检查。扩展回归通过 125 项，筛除 16 项。最后的静态检查、性能生成 HTTP 流程、契约及架构复查通过 47 项。另执行单基线迁移与注释检查。不同批次有重叠，不合并计数。
- AI Worker 执行 `uv run --locked --group dev python -m unittest discover -s tests -v`，735 项中 5 项跳过，其余通过。模型调用使用测试替身。Ruff 检查通过。
- Perf Worker 执行 `uv run --locked --extra dev python -m pytest -q`，132 项通过。Ruff、格式、mypy 通过。
- Studio 定向 Vitest 覆盖性能模块、全景、卡片、候选工作区与方案编辑，11 个文件共 161 项通过。类型、构建、包体、主题、CSS、Tailwind 与边界分别检查。完整 `npm run verify` 在原有接口库 SoftwareRepositoryTree.tsx 的函数及文件行数限制处停止，单独执行 `npm run check:size` 同样报该文件。未提高上限。临时 Vite 组件预览在深色 1190px 和浅色 390px 下无页面横向溢出，Vite 客户端报告 send 连接错误，未作为完整页面验收。
- 未部署或重启应用，未对外部业务环境发起压测。真实 GitLab、LLM、MySQL 并发与 Prometheus 完整联调尚未验收。发布时先升级 Worker，避免旧版本领取新任务。

## 本地默认技能库

控制面通过 `uv run --locked python -m testing_agent.cli.skills` 指定仅含本次三个技能的源目录完成发布。按默认技能 manifest 逐项取回对象字节，对比路径集合、清单摘要和工作树 SHA-256。全部六项一致。

```text
mtx-analyze-performance-scenarios/SKILL.md e4f622725d920ebe7837d1375eaf1003fa4bf4720512b931ac7328a82dc88a4c
mtx-analyze-performance-scenarios/references/output.schema.json 9749c338a88e7bd723c9e374d8562c3f4901d39edc0470e9bfc6c6f061f7100d
mtx-design-performance-test-plan/SKILL.md b44d613246fd4e2ece031c001057e2e7436ede56f268ab905e12963756ba9bc4
mtx-design-performance-test-plan/references/output.schema.json d8f655a8bea81cc0ec62d16111c3c2ae08ae72efd85bf2c6e7aca56bc51645f5
mtx-generate-performance-test-case/SKILL.md accc35a8e63f000cd14a600d0b8ab6f0ee6fcb18929823e876f9aa567a19591a
mtx-generate-performance-test-case/references/output.schema.json 2feda313d2dd0aa12fb84f2756d6b49b627543489c779ccdc8dad6101297e30b
```
