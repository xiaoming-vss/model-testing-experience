# Agent v1 授权与命令契约

依据 [ADR 0072](../control-plane/adr/0072-agent-cli-boundary.md)和 [ADR 0073](../control-plane/adr/0073-agent-pilot.md)实现首批受限查询与授权端点。权威字段见[生成目录](../../apps/cli/internal/catalog/contract.json)。每个 request 和 response 都是独立 JSON Schema Draft 7。命令 request 表示 CLI 解析完类型的参数，parameters 指明 URL 路径、查询字段、POST 请求体或仅本地生效的参数。response 表示平台响应，CLI 元数据不在此响应内。所有对象拒绝多余字段。

## 迭代与需求创建

[ADR 0082](../control-plane/adr/0082-agent-resource-creation.md)定义两项独立、默认关闭的项目授权。以下路径均相对于 /v1/agent。

| 命令 | POST 路径 | 项目操作 |
| --- | --- | --- |
| sprint.preview / sprint.create | projects/{projectId}/sprints/preview 和 projects/{projectId}/sprints | sprint:create |
| requirement.preview / requirement.create | sprints/{sprintId}/requirements/preview 和 sprints/{sprintId}/requirements | requirement:create |

两步均发送 requestId 和 content。content 为 UTF-8 JSON 对象的字符串，CLI 从最多 1 MiB 的文件读取。确认另传 previewToken，绑定当前授权、操作、项目、父级、请求编号和规范化内容，有效期 600 秒。成功重放返回原编号与 replayed=true。不同内容复用已成功的请求编号返回 request_conflict，父级内同名返回 name_conflict。预览不占用名称。确认时再次核对权限与父级。

## 控制面与 CLI 的查询映射

| 名称 | 归属判定与响应约束 |
| --- | --- |
| auth.whoami | 仅凭据本人，返回 userId、name。self:read 隐含于有效身份，不是项目操作 |
| project.list | [项目服务](../../apps/control-plane/src/testing_agent/services/project.py)的用户可见集再与 project:read 项目求交，过滤后计数。禁止透出成员权限和管理员字段 |
| sprint.list | [迭代服务](../../apps/control-plane/src/testing_agent/services/sprint.py)按项目读取，另查 sprint:read |
| requirement.list | [需求服务](../../apps/control-plane/src/testing_agent/services/requirement.py)先从迭代解析项目，再按 requirement:read 分页，每页 1 至 100 |
| requirement.get | 需求 → 迭代 → 项目。只提供获准正文与摘要，无原始下载地址。缺失正文不等于无需求 |
| case.list | [项目用例检索](../../apps/control-plane/src/testing_agent/services/function_test_case.py)按项目、可选需求及失效标记筛选。传入需求时另校验同项目。每页 1 至 200，省略失效标记与显式 false 分开 |
| case.get | [用例归属服务](../../apps/control-plane/src/testing_agent/services/function_case_access.py)反查测试集 → 需求 → 迭代 → 项目，校验 case:read。仅投影文本步骤，结构化内容未转换时不据此判断完整覆盖 |
| generation.plan | GET 需求生成图谱下的 plans/{goal}，generation:read。按必要依赖返回 steps 和 nextStage，regenerate 默认 false，仅影响目标阶段。见[规划决策](../control-plane/adr/0081-agent-goal-plan.md) |
| generation.graph | 按需求返回五条生成链的扁平阶段列表，含必选、可选上游和建议衔接。generation:read |
| generation.status | 查询单个链与阶段的状态及当前采用候选编号，未采用时为 null。generation:read |
| candidate.list | 按需求、链和阶段分页返回候选编号、快照、生成方式、处置、采用标记和创建时间。每页最多 100 条。generation:read |
| candidate.get | 在同一作用域下读取指定候选正文、格式及冻结依据编号。只允许 candidate:read，不返回写操作令牌或完整快照 |
| generation.models | generation:run 与项目 execute。只列本人可用连接的编号和名称 |
| generation.run | generation:run 与项目 execute。POST 指定连接、请求 UUID 与可选 UI 仓库，返回 requestId、attemptId、replayed |
| generation.progress | generation:read。读取本授权发起的尝试，返回状态、模块计数、失败类别和候选编号 |
| generation.wait | 与 progress 共用 GET，timeout 在本机控制轮询截止时间 |
| generation.cancel | generation:cancel 与项目 execute。仅原授权可以 POST 空对象，重复取消幂等，其他终态返回 409 |
| external.prepare | GET 指定需求、功能链阶段。返回尝试编号、专业 Skill 名称、规则摘要、说明、JSON 结构与输入 |
| external.submit | POST 尝试编号及原始 JSON 文本。CLI 的 file 字段为本地路径，仅读取文件内容发送给平台。返回 attemptId、candidateId、replayed |
| review.get | GET 候选快照自检状态、轮次、建议、问题、答复及父子编号 |
| review.record | POST 含 content 的对象。读取本地报告或答复 JSON 文件并发送原文。首次报告和每个答复只接受相同内容重放 |
| review.prepare | GET 修订依据，附带原候选、版本化自检与已收集答复 |
| review.submit | POST 本次 attemptId 及修订产物原文。子候选独立校验，返回编号和重放标志 |

[外部自检](../control-plane/adr/0080-agent-candidate-self-check.md)使用功能链阶段下的 candidates/{candidateId}/snapshots/{snapshotId}/review 和其 /revision 子路径。四项操作均要求 generation:self-check 及同项目的需求、图谱与候选读取权限，完整用例另需 case:read。准备修订和提交还要求 generation:external。返回的答复仅表示外部 Agent 声明的来源。详见[操作手册](README.md)。

[外部生成](../control-plane/adr/0079-agent-external-generation.md)的两项命令共用 /v1/agent/requirements/{requirementId}/generation/function/stages/{stage}/external。目录主权限 generation:external 还须与同项目 requirement:read、generation:read 和 candidate:read 同时有效。detailed_cases 另查 case:read。两次请求都重新校验当前用户项目读取和执行权限。默认登录和 --platform-ai 不申请外部生成权限。

[平台阶段派发](../control-plane/adr/0078-agent-platform-generation.md)只接受当前采用输入。wait 的非零退出允许携带最近一次进度，派发结果不确定时 CLI 可返回请求 UUID 供原样重放。两者属于本地诊断，不改变控制面错误格式。

[四项新增查询](../control-plane/adr/0077-agent-generation-reads.md)沿用原有生成链服务，未初始化的阶段不会因查询而创建。授权列表的 supportedOperations 指示设备和 PAT 可申请的范围，不代表实际授权。

控制面在既有用户检查之外，逐次验证项目与操作配对。列表 total 为授权范围内总数。ID 始终为非空字符串。时间为带时区的日期时间字符串，来源空时间在 DTO 层归一为 null。分页默认 1 和 20，路径参数必填。调用方不能提供认证头。

## Studio、控制面与 CLI 的授权交接

以下均使用 POST。以名称加 .request 和 .response 在 schemas 中查找结构。拒绝或过期等失败使用公共 error，保留非零业务码和脱敏消息，data 为 null。撤销无请求正文。

| 名称 | 路径 | 身份与行为 |
| --- | --- | --- |
| device | /v1/agent-auth/device | 限流发起，设备秘密只保留在本机，用户只需短码和验证地址 |
| inspect | /v1/agent-hub/device/inspect | 登录本人核对客户端、请求范围与期限 |
| decision | /v1/agent-hub/device/decision | 本人批准时提供非空项目操作对和到期时间，拒绝时禁止带授权范围 |
| exchange | /v1/agent-auth/exchange | pending 和 slow_down 仅带间隔，issued 仅一次返回令牌 |
| pat | /v1/agent-hub/pats | 登录本人签发，创建响应只展示一次 |
| revoke | /v1/agent-hub/grants/{grantId}/revoke 或 /v1/agent/session/revoke | 分别由本人会话撤销指定授权或当前 Agent 撤销自身 |

授权范围按项目与操作配对去重。空数组、整组笛卡尔积表达、未登记的操作和多余字段均拒绝。批准时与兑换时须在服务端核对请求范围、账号、到期与当前项目权限。结构验证无法证明授权有效、令牌仅消费一次或业务数据已正确裁剪。

## 三方复核

[共享样例](../../tests/fixtures/agent_v1.json)的每行依次为契约键、期望是否符合结构、合成数据。[消费者检查](../../tests/test_agent_cli_contract.py)构建 Go 程序，逐项比对实际 schema 输出，再用控制面 Python 环境的 jsonschema 与 Studio Node 环境的 Ajv 校验相同样例。Ajv 来自现有 npm 锁定依赖树，仅用于仓库检查。另由[来源检查](../../tests/test_agent_cli_sources.py)核对原有查询和真实 Agent OpenAPI 的字段及参数。管理页面额外调用 GET /v1/agent-hub/grants 与 GET /v1/agent-hub/audit，按 page 分页，每页 20 条。
