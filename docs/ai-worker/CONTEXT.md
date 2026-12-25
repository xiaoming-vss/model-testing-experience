# AI 测试任务 Worker

本上下文负责接收平台派发的 AI 测试任务，并生成可回传平台的测试产物。它是拉取式 Worker，默认不监听端口；部署时设置 `TESTING_AGENT_HEALTH_PORT` 才提供 `/healthz` 探针。

## Language

**性能生成候选**：
`perf_case_generate` 按阶段分别运行 `mtx-analyze-performance-scenarios`、`mtx-design-performance-test-plan` 或 `mtx-generate-performance-test-case`。前两阶段通过检查点回传，末阶段以 JSON 文本回传。每次只处理冻结的 perfInput，校验版本、来源、负载、业务链及变量。选择源码时使用发起人授权分别检出所选后端或全栈仓库的冻结提交，按绑定 ID 校验证据归属、相对路径及行号。执行器不发起压测。独立审查按 [ADR 0059](../control-plane/adr/0059-performance-independent-review.md) 使用分离的模型会话，结果随检查点或最终结果的摘要回传。
_Avoid_: k6 脚本生成


**仓库源码**：
`ui_case_generate` 任务首阶段快照携带的单个前端仓库 pin（仓库、分支、冻结 commit）和 `gitlabCredentialsUrl`。Worker 使用本次 UI 发起人的个人 GitLab 凭据克隆该 commit，检出后的整个仓库目录是三阶段共用的源码根，`.git` 在交给模型前删除。
_Avoid_: 源码归档、源码 ZIP、源码包

**UI 元素盘点**：
UI 用例生成首阶段候选。正式功能用例圈定检查范围，`mtx-extract-ui-test-surface` 先从冻结源码盘点登录页、页面、容器、控件和交互，`mtx-verify-ui-surface` 再用任务独享的 Playwright MCP 会话逐项核验并补采源码未覆盖的运行时元素。产物是 `ui_test_surface/1.0`，源码候选和运行时证据分开标记，不做需求目标匹配，不写入元素库。
_Avoid_: 正式元素、已入库元素、目标匹配结果、页面盘点契约

**UI 测试用例**：
由 `ui_case_generate` 生成的可执行 UI 自动化用例；任务产物是 YAML 顶层列表，每一项均包含 `name`、`enabled`、`stepsJson` 和 `orderNo`。
_Avoid_: UI 用例 JSON、测试步骤列表

**用例编号**：
功能用例产物中的 `case_id`，由平台在生成校验通过后分配，UUID，跨所有用例集唯一，代表用例身份。修订时按「同模块 + 标题」→「同模块 + 内容」→「同模块 + 相对顺序」依次认回旧用例：编辑不改编号，只有用例被删除时其编号才随之消失，且永不复用。技能或模型输出的同名值一律丢弃。
_Avoid_: 模型生成的编号、集合内顺序编号

**系统默认技能**：
平台统一维护、所有项目自动可用的任务执行能力。项目成员不可修改，更新直接覆盖，不保留历史版本。
_Avoid_: 项目预置包、手工技能包

**技能按需获取**：
任务执行前获取当前阶段所需默认技能的过程。项目自定义技能本期不自动参与任务执行。
_Avoid_: 技能预置

**需求软件仓库关联**：
需求与软件仓库、工作分支、基线分支的关联，一个需求可关联多个软件仓库；代码风险分析按关联拉取固定 commit 的代码。基线分支在关联时必填，不再从历史迭代推断。
_Avoid_: 代码绑定、需求绑定

**任务租约**：
控制面按 started、heartbeat 和 progress 续租的执行权。Worker 从续租请求发出时刻起算本地租约。心跳确认终态、明确拒绝、连续心跳失败或窗口到期时，Worker 停止该任务，取消在途模型调用并丢弃迟到的普通结果。迟到的成功响应无法恢复租约。
_Avoid_: 无限执行权、本地超时替代租约

**结果 outbox**：
完成回传失败时原子保存最终 `TaskResult` 的本地目录。只在租约仍有效时重试，不重新调用模型；过期结果仅保留诊断，不再投递。
_Avoid_: 结果重跑、模型输出缓存

**检查点 outbox**：
非末阶段候选在原尝试中进入人工审核前，Worker 先在独立目录原子保存候选、交付方式和发送预算。协商 V1 后按任务、尝试、阶段和摘要确认回执。原租约结束后可核对精确回执。未协商的领取按旧版进度协议交付，响应丢失时记录交付未知。

**取消**：
AI 队列没有停止信号，Worker 不产生 `canceled`；该状态仅为控制面协议兼容保留。
_Avoid_: AI 任务取消、stopRequested

**代码工作区**：
每次代码风险分析 run 在任务 workspace 的 `runs/<attemptId>/code/` 下为每个关联软件仓库绑定的 Git 仓库检出固定 commit 的代码；模型通过只读工具在此工作区读取文件。成功 run 删除工作区，失败 run 保留 24 小时供排查。
_Avoid_: 共享代码目录、全局缓存

**仓库画像**：
人工运行的独立辅助任务，读取当前采用的材料整理结果和全部需求关联软件仓库，只 checkout 各仓库工作分支 HEAD，用只读工具判断仓库角色并输出固定 JSON。成功结果形成画像候选，采用后可供 UI 生成选择前端仓库、分支和 HEAD commit；画像正文不注入下游 prompt。工作区成功删除、失败保留 24 小时。本条定义画像的内容、生成边界和输出结构；控制面任务字段与 Studio 展示引用本条。
_Avoid_: 代码风险画像、仓库分析报告

**不可分析仓库**：
仓库画像快照或工作区准备阶段无法解析授权、分支或 HEAD 的仓库；Worker 在结果中补为 `role=unknown`、`confidence=0`、`evidence=[]`，其他仓库继续分析。全部仓库不可分析时本次运行失败。
_Avoid_: 忽略仓库、部分成功

**上下文回执**：
代码分析 skill 就绪前，占位 prompt 要求模型回传的 YAML 结构；记录收到的仓库/HEAD commit、模型摘要、读取文件与使用工具，用于验证代码上下文确实送达模型，不代表正式风险结论。
_Avoid_: 风险报告、正式分析结果

**需求评审报告**：
需求分析首阶段生成的提示性结构化报告，由 Worker 生成。字段、评审语义和阶段边界以[控制面上下文](../control-plane/CONTEXT.md)的「需求评审报告」为准；报告只供人工判断，不阻断材料整理，也不传给下游阶段。
_Avoid_: 需求理解、材料整理结果

**材料整理结果**：
需求分析第二阶段整理并审核的结构化材料，保留业务流程、操作、交互、来源和问题。用户确认的业务规则和明确的排除范围进入对应功能说明。功能用例生成与代码风险分析复用该产物。需求分析包含提示性需求评审、材料整理、历史需求关联和历史用例核验四个相互独立的阶段。
_Avoid_: 增强文本

**测试点依据与覆盖复核**：
功能测试点生成后，以冻结材料、已确认答复和本期范围核对依据、覆盖和拆分。遗漏意见指向有依据、可判定的目标。影响验收的业务问题归材料整理和测试范围风险分析确认。复核由模型执行，结论仍需人工判断。

**继续优化图片**：
随阶段修订指令提交的 PNG/JPEG 截图，由控制面冻结在本轮尝试的输入快照中；Worker 按任务票据下载后作为多模态媒体输入，不进入生成产物正文。
_Avoid_: 需求材料图片、富文本图片

**历史需求关联**：
`requirement_analysis` 的 `historical_requirement_relations` 阶段。从控制面冻结的整理条目、历史候选和已确认关系中分析需求关联及规则变化，通过独立尝试调用 `mtx-analyze-historical-requirement-relations`。读取 `run.sourceContent` 中 0.1 输入，校验结果对本次材料和条目的引用，再回传候选。历史候选为空时生成空关联结果。

**历史用例核验**

`requirement_analysis` 的 `historical_test_case_verification` 阶段。读取当前采用的历史需求关联产生的冻结规则批次，以独立会话调用 `mtx-verify-historical-test-cases`。首轮按条校验命中片段或完整用例，只有片段可以补读。仅在完整快照证明原验证目标已全部取消时建议失效，保留原目标的操作或预期变化按需修改。见 [ADR 0063](../control-plane/adr/0063-history-goal-continuity.md)。0.2 运行输入按用例归集影响项，并提供已确认规则与明确排除项。每条用例形成一个最终结论。失效建议另开独立会话核对当前已确认的取消依据，存疑时退回待确认。各批通过校验后，在两个独立会话中统一规划、复核补测点，跨规则去重，随阶段终态回传。见 [ADR 0061](../control-plane/adr/0061-history-case-review.md)。0.3 运行对每条最终需修改结论编写完整草稿，并独立复核原验证目标、正反方向和步骤条件。核验结果只作为完整用例的上游输入。控制面在完整用例导入时统一处理正式库变更，见[控制面 ADR 0069 的历史变更规则](../control-plane/adr/0069-functional-change-list.md)和 [ADR 0095 的分批导入规则](../control-plane/adr/0095-functional-selective-batch-import.md)。

**待维护用例**：
因本次规则影响而需要修改或建议失效的正式历史功能用例。证据不足的用例进入待确认。

**补测测试点**：
历史用例核验提炼的覆盖候选，用一句话说明新增或变化行为的验证目标与必要适用条件，并关联来源规则。

**现有测试内容**：
代码风险分析快照输入中，该需求下全部有效功能/API/UI 用例（已失效用例不进入输入）的定义与执行状态（API/UI 取最近一次 run）；模型据此判断影响面。冻结快照生成后用例再失效不影响本次 run。
_Avoid_: 受影响用例（那是输出子集，勿与输入混用）

**受影响用例**：
风险分析报告中标出的、被代码改动影响的已有用例子集。
_Avoid_: 受影响测试、被影响用例

## 任务类型

`worker/dispatcher.py` 分派以下任务，未知类型返回 `不支持的任务类型: <type>`：

`requirement_analysis`、`functional_case_generate`、`api_case_generate`、`ui_case_generate`、`code_risk_analysis`、`repository_profile`、`test_report_generate`、`test_order_graph`、`test_order_case_visualization`、`api_interface_match`

前八种是生成类任务，沿用候选、审核或运行结果协议。`test_order_case_visualization` 是单阶段辅助阅读任务：控制面读取执行条目冻结正文，Worker 通过 `mtx-analyze-case-visualization` 返回 `ready`、`partial` 或 `unsupported`，不进入候选审核或正式资产导入；其输入、输出上限和失败语义见[单条目图解任务](case-visualization.md)。该类型不是待删除的旧协议，而是当前受支持的辅助任务；移除前必须同时更新控制面任务创建、Worker 分派、默认技能和 Studio 入口。

`functional_case_generate` 的 `relation_analysis` 阶段为需求画布生成用例图谱。控制面冻结所选完整用例版本及其生成时使用的材料整理结果，首次生成和重新生成均只将这两份内容交给 `mtx-analyze-test-case-relations`。输出沿用关系协议 2.0。

`api_interface_match` 是独立的候选辅助任务。它依据冻结材料和授权目录生成证据与候选。统一接口配置由控制面归一和采用，`api_case_generate` 接收普通接口库定义快照；历史确认来源继续消费原确认上下文。见[统一接口配置](../control-plane/api-interface-config-contract.md)和[历史确认来源](api-interface-match.md)。

`test_order_graph` 的图谱输入由控制端组装（需求、用例、需求用例关联）经 `configJson.graphInput` 传入，`cases[]` 字段名与 `mtx-analyze-test-case-relations` 的输入契约一致，因此不需要转换层。执行时使用 `update-test-case-graph` 按批次累积图谱。
