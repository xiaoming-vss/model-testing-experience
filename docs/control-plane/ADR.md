# Control-plane ADR 索引

- 状态：现行
- 负责人：control-plane maintainers
- 最近复核：2026-12-02
- 复核周期：每季度
- 适用范围：`docs/control-plane/adr/`
- 变更/废弃：按[规范变更检查清单](../agents/domain.md#规范变更检查清单)执行。

仓库级导航见[文档总索引](../README.md)，跨项目长期记录见[长期记录](../records/README.md)。

## 决策列表

- [0001 功能测试的执行结果由平台拥有](adr/0001-platform-owns-functional-test-execution-results.md)
- [0002 测试单不带轮次，多轮执行即多张测试单](adr/0002-test-order-has-no-rounds.md)
- [0003 候选生成结果可以删除，已导入的也不阻止](adr/0003-candidate-run-deletion.md)
- [0004 平台内置 Bug 资源与禅道缺陷并存](adr/0004-native-bug-resource.md)
- [0005 Bug 生命周期对齐禅道](adr/0005-bug-zentao-lifecycle.md)
- [0006 独立集成执行与持久化写入意图](adr/0006-independent-integration-execution.md)
- [0007 正文漂移按平台内容覆盖禅道](adr/0007-description-drift-overwrite.md)
- [0008 裁剪只写留痕列并单源化 LLM 凭据](adr/0008-trim-writeonly-columns-and-single-source-llm-credentials.md)
- [0009 测试报告与测试单图谱支持逐条删除](adr/0009-auxiliary-ai-history-deletion.md)
- [0010 统一 AI 执行模型](adr/0010-unified-ai-execution.md)
- [0011 UI 生成改用仓库画像版本作为源码来源](adr/0011-ui-generation-repository-source.md)
- [0012 接口库作为项目级测试生成输入](adr/0012-project-interface-library.md)
- [0013 软件仓库作为代码上下文，API 生成改用接口库](adr/0013-software-repository-and-interface-library-api-generation.md)
- [0014 预发布阶段单一基线](adr/0014-pre-release-single-baseline.md)
- [0015 软件仓库直接绑定 GitLab 仓库](adr/0015-software-repository-direct-gitlab-binding.md)
- [0016 接口库标签分组与导入标签归属](adr/0016-interface-library-tag-groups.md)
- [0017 API 生成先设计后生成](adr/0017-api-design-before-generation.md)
- [0018 需求评审作为提示性首阶段](adr/0018-requirement-review-advisory.md)
- [0019 性能运行冻结监控接入快照，首期只提供 Grafana 入口](adr/0019-performance-monitoring-snapshot.md)
- [0020 性能测试首期只保留 Remote Write 监控接入](adr/0020-performance-remote-write-only.md)
- [0021 性能测试集按顺序串行执行用例](adr/0021-performance-suite-serial-execution.md)
- [0022 移除性能测试集与用例的启用状态](adr/0022-remove-performance-enabled-state.md)
- [0023 禅道/GitLab 连接的传输安全策略](adr/0023-external-connection-transport-security.md)
- [0024 生成链多候选与唯一当前结果](adr/0024-generation-candidates-current.md)
- [0025 阶段采用是独立指针](adr/0025-independent-stage-adoption.md)
- [0026 用例失效是独立的生命周期标记](adr/0026-case-invalidation-marker.md)
- [0027 API/UI 测试集归项目所有，需求仅作可选关联](adr/0027-project-owned-api-ui-test-suites.md)
- [0028 历史需求关联阶段](adr/0028-historical-requirement-relations-stage.md)
- [0029 历史用例核验阶段](adr/0029-historical-test-case-verification-stage.md)
- [0030 历史用例核验以测试点表达补测建议](adr/0030-historical-supplemental-test-points.md)
- [0031 删除候选是物理删除](adr/0031-candidate-removal-is-physical-delete.md)
- [0032 重放只对原身份幂等](adr/0032-replays-are-idempotent-for-the-original-identity.md)
- [0033 软件仓库拥有元素库](adr/0033-software-repository-ui-element-library.md)
- [0034 退役独立多阶段执行](adr/0034-retire-independent-multistage-execution.md)
- [0035 退役旧连接管理路由与禅道 REST 通道](adr/0035-retire-legacy-connection-routes-and-zentao-rest-channel.md)
- [0036 禅道反向拉取应用同时校验两端摘要](adr/0036-zentao-pull-apply-checks-both-digests.md)
- [0037 已拒绝候选可以删除](adr/0037-rejected-candidate-deletion.md)
- [0038 完整用例生成前归并测试点和核对历史覆盖](adr/0038-plan-complete-cases-with-history.md)
- [0039 按需求生成待审核元素控件清单](adr/0039-requirement-driven-ui-element-checklist.md)
- [0040 首阶段按页面盘点 UI 元素](adr/0040-ui-element-state-inventory.md)
- [0041 首阶段源码盘点优先，DOM 只做核验与补采](adr/0041-source-first-ui-surface-verification.md)
- [0042 API 用例支持 multipart 文件上传](adr/0042-api-case-file-upload.md)
- [0043 禅道只保留项目绑定，执行与需求按需选择](adr/0043-zentao-project-only-binding-with-on-demand-execution-story.md)
- [0044 功能测试点保存已确认的判据](adr/0044-confirmed-function-test-point-criteria.md)
- [0045 功能测试澄清由材料整理和范围分析负责](adr/0045-clarify-before-functional-test-points.md)
- [0048 需求接口匹配与确认来源](adr/0048-api-interface-match-confirmation.md)
- [0049 统一 API 接口配置采用](adr/0049-unified-api-interface-configuration.md)
- [0051 API 依赖场景集合](adr/0051-api-scenario-collections.md)
- [0052 API 接口配置先捕获接口](adr/0052-api-interface-capture.md)
- [0053 Worker 领取证明与 AI 检查点回执](adr/0053-worker-lease-proof-and-checkpoint-receipt.md)
- [0060 历史关联补全入口证据，历史用例按规则相关性分级](adr/0060-history-retrieval.md)
- [0061 按用例综合核验与跨规则补测复核](adr/0061-history-case-review.md)
- [0063 历史用例按原验证目标区分修改与失效](adr/0063-history-goal-continuity.md)
- [0064 历史用例修改草稿与逐条审核](adr/0064-history-case-drafts.md)
