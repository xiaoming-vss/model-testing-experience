# Skill 文件夹管理与默认技能

基础服务中的 Skill 库合并展示全局默认技能与当前项目自定义技能。默认技能通过全局查询自动对已有／新项目可见，不为项目复制文件；项目所有者仅能维护自定义技能。

> 下文发布验证记录中的 `.scratch/...` 路径是本地一次性证据，不随仓库提供；skill 的当前发布状态以本文结论、控制面清单和实际 S3 回读为准，不依赖这些本地路径存在。

材料整理与功能生成共用 `mtx-resolve-adopted-feedback`。部署 [ADR 0089](adr/0089-functional-skill-inputs.md) 时先同步该技能、`mtx-analyze-functional-requirements` 和 `mtx-generate-traceable-test-points`，回读清单和文件核对路径、大小与 SHA-256，再更新 Worker。提取和复核使用同一份已发布规则，不在代码里维护副本。

完整用例的规划、生成和审核默认技能须与 Worker 同步发布。先更新 `mtx-plan-functional-case-generation`、`mtx-generate-solution-test-cases`、`mtx-review-functional-test-cases`，逐文件比对路径、字节数及 SHA-256，再启动对应 Worker。见 [ADR 0086](adr/0086-functional-skill-review.md)。

## 初始化与覆盖更新

默认技能源随代码维护在 `apps/control-plane/default-skills/`，构建镜像时复制到 `/app/default-skills`。

本地在控制面目录使用其既有配置（`config/local.toml` 或 `APP_CONF`）：

```sh
uv run --locked alembic upgrade head
uv run --locked python -m testing_agent.cli.skills default-skills
```

Kubernetes 由 control-plane chart 的 `skillsSync` Job 在 post-install/post-upgrade 自动执行同一命令；需要 `config.storage.s3.enabled=true`，设为 `false` 时跳过。同步按内容签名跳过未变化的技能，重复升级不会产生新的 S3 批次。也可以在 Pod 内手工执行 `/app/default-skills` 重试。

更新技能时修改 `apps/control-plane/default-skills/`，重建控制面镜像并 `helm upgrade`。脚本不读取 Worker 私有目录。同名技能整体替换，不递增版本，不提供回滚；源目录中删除的文件再次同步后不再出现在清单中。删除整个源技能文件夹不会在普通同步时自动删除系统技能；需要显式追加 `--prune`，同步完成后删除源目录中已不存在的系统默认技能（项目自定义技能不受影响），命令为 `uv run --locked python -m testing_agent.cli.skills /app/default-skills --prune`。

历史迁移 `20260927_0021` 按已确认需求丢弃旧压缩包技能记录，将其关联文件交给 S3 清理流程，不做压缩包数据迁移；该调整已并入当前唯一 baseline，空库执行 `alembic upgrade head` 即可。默认技能是 `project_id=NULL`、`scope_key=system` 的资源，自定义技能使用项目 ID 作为 scope。唯一约束为 scope + 文件夹名。

## 上传和下载

1. 前端选择单个文件夹，要求根目录有 `SKILL.md`。标识取文件夹名（1–128 字符，以字母或数字开头，后续允许字母、数字、点、横线、下划线）。
2. 每个文件通过统一上传接口以 `purpose=project_skill` 直传 S3；此用途要求项目管理权限，允许脚本、无扩展名及空文件，不再限制 ZIP/TAR。
3. 文件全部完成校验后，`POST /v1/projects/{projectId}/skills` 提交 `{name, files: [{path, fileId}]}`。path 相对技能根目录，不包含外层文件夹名。
4. 后端校验项目、上传人、用途、文件名、路径及完整清单后一次性发布。最多 2000 个文件，总大小不超过统一 S3 单文件上限；拒绝路径穿越、重复路径及文件／目录冲突。
5. 同项目同名自定义技能覆盖当前文件集合；禁止与系统默认技能同名。默认技能在后端也禁止删除。
6. `GET /v1/projects/{projectId}/skills/{skillId}/download` 验证读权限后临时组装 ZIP 下载；压缩仅用于导出，不保留 ZIP 原件。列表无版本字段，包含来源、文件数、大小及更新时间。

旧文件在切换后标记为 deleting，等待签名有效期结束后由统一清理器回收。平台仍只展示当前
清单，不增加业务版本或历史回滚入口。用户已确认物理对象使用发布批次目录：
`<prefix>/skills/system/<技能名>/<批次UUID>/<相对路径>` 或
`<prefix>/skills/projects/<项目ID>/<技能名>/<批次UUID>/<相对路径>`。
下载 ZIP 的目录仍是 `<技能名>/<相对路径>`，文件 ID、Worker 接口和前端操作方式不变。

发布先用短事务登记每个目标对象的核验凭据，再在事务外复制/上传并检查内容；全部完成后，
短事务重新检查当前权限、源文件、清单摘要及复制许可，原子切换完整清单。并发发布发生
变化时返回 409，权限撤销返回拒绝；不以过期结果覆盖当前技能。目标键从不复用，旧下载
链接在原有效期内仍读到旧内容。失败的新批次不影响当前清单，不需要回写旧对象作补偿。
明确完成的失败对象可以回收；传输超时、取消或进程中断保留未知对象记录并轮转清理，
不能把本地异常当成远端写入已经终止。

旧固定路径及更早的 ID 路径继续可读；可以执行
`uv run --locked python -m testing_agent.cli.skills --migrate-paths` 转为独立批次目录。
迁移保留技能及文件 ID，已是批次路径时重复执行不复制；旧对象等待签名有效期后回收。
系统默认技能同步、项目技能上传和路径迁移采用同一发布协议。旧路径只读兼容，新的发布
与文件名修复均不会再向可能被旧清理任务持有的对象键写入。

升级到迁移 0047 后部署代码。首次切换必须停止旧版发布/文件名修复/清理进程并等待在途
存储请求完成，禁止新旧发布方式混用；滚动保留旧固定路径写入会破坏不可变键前提。
回退前同样暂停写入和清理、排空在途操作；保留核验凭据及文件元数据，不通过删表解除
降级保护。新目录不影响旧文件的授权下载，但不能把重新启用固定路径覆盖当成安全回退。

## Worker

`GET /internal/ai-worker/tasks/{taskId}/skills/{name}?workerId=...` 返回当前默认技能文件清单；其 `/files/{fileId}` 子路由返回单文件 S3 票据。两者均要求 Worker Token、任务所属 Worker、有效租约及执行者有效授权；只提供系统默认技能。签名响应 no-store，不向 S3 传 Worker Token。

任务／阶段映射保持 Worker 原有技能名称。每次执行先完整拉取到临时目录并验证内容，再提供给执行器；任务之间目录隔离。默认技能缺失、网络或校验失败均中止准备，不静默使用过期技能。自定义技能本期仅管理，不改变任务选择。

### UI 录制技能

[UI 录制生成](ui-recorded-generation.md)仅使用 `mtx-record-ui-test-case`。同步时核对 `SKILL.md` 和 `prompts/repair.md`。2026-10-29 和 2026-11-13 的 UI 技能发布记录仅供历史追溯，当前规则见 [ADR 0096](adr/0096-single-stage-browser-use-ui-recording.md)。

### 性能生成技能

性能生成使用 `mtx-analyze-performance-scenarios`、`mtx-design-performance-test-plan`、`mtx-generate-performance-test-case`。每个目录包含技能说明和输出 Schema。按上文同步并核对相对路径及 SHA-256 后，再发起真实生成。输入、输出和引用规则见[性能生成契约](../records/2026-12-14-perf-skills/README.md)。

### API 用例设计技能发布校验

发布 `api-case-designer` 时，使用目标 AI Worker 所连接的控制面及其默认 Skill Store。同步以同名技能整个目录为单位。只发布此技能时，将合入版本的 `api-case-designer/` 完整复制到独立临时源目录，在控制面目录使用该环境的既有配置执行 `uv run --locked python -m testing_agent.cli.skills "$skill_source"`，其中 `skill_source` 是包含该技能子目录的临时源目录。

发布前通过该控制面的 Skill 下载入口回读现行系统默认技能，保留按相对路径排序的文件清单和各文件 SHA-256。用同一方法从待发布源目录生成预期清单。发布后重新下载现行技能，在解包的 `api-case-designer/` 目录执行同一命令，并用 `diff -u` 对比预期与实际清单。逐项匹配路径和本地计算所得的内容摘要。

```sh
find . -type f -print0 | sort -z | xargs -0 sha256sum
```

运行 Worker 装载合入版本的校验代码后，新的 `api_design` 派发会获取该系统默认技能。Worker 读取当前清单和各文件签名票据，校验大小与 SHA-256，再写入任务工作区的 `skills/api-case-designer/`。验收使用原已审核提取作为设计输入。

## 本地初始化验证（2026-09-27）

当时本地 MySQL 已升级到 `20260927_0021`（含前置 Bug 迁移 `0020`；历史记录，当前 baseline 已包含）。迁移前旧技能记录为 0；MySQL 在移除旧唯一索引前建立独立项目索引，保持外键有效。指定源目录的 12 个默认技能、62 个文件已同步到真实 S3，并逐文件签名下载比对源内容；两个现有项目均可读取 12 个默认技能。无在途 AI 任务时已重启 Worker，新进程正常轮询。未调用真实模型生成任务；自动化浏览器未登录，尚未完成登录后的视觉验收。


2026-09-27 路径迁移已在本地完成：13 个 Skill、67 个文件（含项目自定义 `testing-case`），新对象路径、文件大小和 SHA-256 逐项校验通过。旧 ID 对象进入签名有效期后的清理流程。

## 两阶段需求分析技能更新（2026-10-06）

按用户要求，从 `/home/xiaoming/下载/skills/default-skill-003` 更新五个系统默认技能：`extract-docx-enhanced-text`、`prd-feature-understanding-skill`、`analyze-functional-requirements`、`generate-solution-test-points`、`generate-solution-test-cases`。使用既有 `sync_builtin_skills` 发布服务，保留其它默认技能与项目自定义技能。共 33 个文件，已逐文件下载真实 S3 内容并比对源文件、清单、大小及 SHA-256，全部一致。

推送与重启前确认 AI 队列无 pending/running 任务。AI Worker 已重启加载新两阶段执行代码并恢复正常轮询；没有调用真实模型，待用户发起新需求分析运行验收。随后用户确认旧流程全部删除：旧中间阶段已从默认库移除，两个现用技能删除五份 legacy 参考文件后重新同步（共 11 个文件）并逐项校验；22 条旧运行及其关联记录已删除。原 AI Worker 已停止领取并等待当前新运行完成；新 AI Worker 已加载清理后的代码并正常轮询。

## 问题闭环更新（2026-10-07）

两个需求分析默认技能更新为：明确答复先写入对应事实或需求理解正文，更新来源及确认状态，再删除已解决问题与相关引用；部分回答只保留剩余缺口，全部解决时 questions=[]。不输出 resolved 问题，不另建问答历史。平台和 Worker 的新输出契约同步收窄；已有已回答产物允许作为 AI 继续优化的输入。

已从 default-skill-003 的两个源目录通过既有发布服务覆盖默认库，共11个文件，真实 S3 下载内容、大小及 SHA-256 逐项一致。AI 队列为空时已重启本地 AI Worker，新进程正常轮询。未替用户提交真实需求审核或调用模型修订业务产物。


## 2026-10-08 Word 与富文本提取技能

从 `/home/xiaoming/下载/skills/default-skill-004` 通过既有 `sync_builtin_skills` 发布服务更新 `extract-docx-enhanced-text`、新增 `extract-richtext-enhanced-text`，其余默认及自定义技能不变。共 10 个文件，已读取真实 S3 对象逐项比对源内容、大小及 SHA-256，全部一致。Word 技能不再接收 TXT 主文档；Worker 按 Word/DOCX 与 richtext 选择第一阶段技能，后续分析逻辑及输出契约一致。详见[两阶段需求分析](../ai-worker/requirement-analysis-two-stage-design.md#2026-10-08-富文本输入接入)。

同步时 AI 队列无 pending/claimed/running 任务，已重启本地 AI Worker 并确认恢复轮询；控制面自动重载后在线 OpenAPI 已注册图片下载接口。未提交真实模型分析或代替用户审核业务产物。


## 2026-10-16 精简需求理解技能

实际源为 `/home/xiaoming/下载/skills/default-skill-004`。发布前对比默认库清单，五个目标技能的原文件与该源及 default-skill-003 完全一致；本次修改当前 004 源，保留历史目录。

通过既有发布服务只更新以下五个默认技能：

- `prd-feature-understanding-skill`：主指令、输出结构、来源说明、Schema 和示例统一为需求理解 2.0；证据集中登记、独立规则集中定义、操作与流程按 ID 引用，省略无记录的可选字段。
- `analyze-functional-requirements`：解析集中证据与规则引用，来源映射仍输出本阶段的字符串数组，复用规则不重复生成分析目标。
- `generate-solution-test-points`：从同一独立规则及实际条件设计测试点，不因多个入口引用重复计数，保持 categories 输出。
- `generate-solution-test-cases`：按证据、操作及规则引用展开已确认测试点，保持 cases 输出和缺口边界。
- `update-test-case-graph`：解析 requirement_content 中序列化的精简需求；规则与流程用于理解，图谱节点仍只来自原始用例，保持图谱输出协议。

只支持需求理解 2.0，材料提取维持独立 1.0 契约。程序中的长篇精简生成指令已删除，由技能维护业务分析方法，程序保留 Schema 校验和有界输出修正。

五个技能通过 quick_validate，技能 Schema 与程序契约一致，示例通过结构及业务引用校验。38 个发布文件已读取真实 S3 对象并逐项核对内容、大小和 SHA-256；非目标技能哈希不变。发布忽略 Python 缓存文件。再次确认 AI 队列为空后，已用原启动参数平滑重启本地 AI Worker，进程存活且已恢复轮询；控制面沿用本地自动重载。平台与当前源均没有 code-risk-analysis，本次没有创建或发布该技能。

未执行真实模型生成；自动校验和示例验证不代表模型对任意需求的实际输出质量已经验收。

### 2026-10-17 需求理解质量整改

当前本地技能源为 `/home/xiaoming/下载/skills/default-skill-005`。已通过默认技能发布服务同步 prd-feature-understanding-skill、analyze-functional-requirements、generate-solution-test-points、generate-solution-test-cases、update-test-case-graph 五项，共 39 个文件，下载内容、大小和 SHA-256 全部核对；其余默认技能未改动。

需求理解新增确认承接、规则去重、阶段放行和状态聚合复核；后续分析、测试点、用例、关系图分别消费确认和冲突边界。保持现有各阶段输出协议；需求理解仅支持 2.0。技能结构及示例验证通过，模拟模型测试验证确认遗漏修正，不代表真实模型输出质量已验收。

第二轮质量整改针对新产物的四类残留问题，更新同一批五项技能并重新发布、回读校验全部 39 个文件：争议事实显式标记状态并局部关联问题；状态清单差异须有明确依据才能区分适用范围；主流程区分业务推进与可选查看；重试路径在同一流程内明确恢复后继。操作通过规则引用减少重复，分页、并发与完成判定分别归属。

不根据“有关联问题”机械否定整条规则，避免误伤已确认部分。现有 2.0 契约已支持局部 unconfirmed/conflicting，未增加程序语义猜测或前端字段。技能结构验证、两组针对性契约样例及 39 项需求分析回归通过；本轮未执行真实模型重新生成，语义改善仍需后续产物验收。

第三轮为窄范围技能修订：仅更新 prd-feature-understanding-skill 的入口指引和质量复核，发布回读验证其 7 个文件，其余默认技能保持原摘要。新增逐断言证据边界、同一操作不同动作的推进条件、优先在同一主流程接回重试节点，以及旧问题逐项处置要求。未知选项只有影响已要求的覆盖时才形成局部问题。未修改程序、输出 Schema 或前端；技能结构与引用路径检查通过，本轮未重新发起真实模型生成。

需求理解技能重整候选（尚未发布）：本地 default-skill-005 中的 prd-feature-understanding-skill 已将入口整理为事实、规则与操作、流程、复核四步，质量参考压缩为统一验收表，保留聚合状态和修订的条件分支。当前远端仍为第三轮发布版本；本地候选仅通过技能结构、引用路径和 JSON 资源检查，等待用户提供输入进行真实生成验收后再决定发布。修改前内容保存在忽略目录 .scratch/requirement-quality-remediation/before-restructure。

本地重整候选已使用用户提供的完整提取输入完成一次真实 deepseek-flash 验证（独立目录，未改平台运行）。应用层第一次生成因 5 个重复控件 ID 失败，修正后结构与 10 项确认来源检查通过；业务审查仍发现争议结论被确认为事实、状态清单直接合并、可选回放进入主路径。候选未达到发布条件，远端继续保留第三轮版本。原始结果与验收记录保存在 .scratch/requirement-quality-remediation/candidate-evaluation/。

需求理解候选已完成多轮真实生成与业务修订验证并发布：更新 prd-feature-understanding-skill 共 9 个文件，逐文件回读内容、大小与 SHA-256 一致，其他系统默认技能摘要保持不变。当前本地来源仍为 `/home/xiaoming/下载/skills/default-skill-005`。

新增来源预检，区分用户原话和上游提取解释；记录独立要求覆盖，保留主体/范围/例外；系统处理和可选查看分开，历史与重试复用主路径；单一候选文件定稿，避免临时简版丢失要求；附带 Schema 与无后继流程质量检查脚本。内部 preflight/coverage 文件不进入最终 2.0 JSON，前端与 API 契约未变。

原始输入为用户 269a0ae3 附件（未人工修订）。最终视频产物通过 Schema、引用、10 项确认来源及选定业务回归检查，保留 3 个实际待确认问题。该结论来自多轮生成与业务审阅后的修订，并非一次生成必过；中间失败结果和中断续跑记录已保留。验收产物、输入摘要与实验记录位于 `.scratch/requirement-quality-remediation/`。模型自查和结构检查不替代最终业务审核。

最终发布版另完成报销/付款跨业务复核：规则和剩余问题在修订前后保持一致，保存/提交、审批/付款、60 秒失败重试、批次聚合、权限和可选查看均核对；原生校验器、确认来源及 skill 流程质量检查通过。两份最终实验的 skill 副本与当前发布源逐文件一致。完整验收边界、失败过程和结果路径见 `.scratch/requirement-quality-remediation/acceptance-report.md`。

## 2026-10-17 第一阶段抽取优化发布

用户确认发布后，从 `/home/xiaoming/下载/skills/default-skill-005` 同步 `extract-docx-enhanced-text` 与 `extract-richtext-enhanced-text`，各6个文件，共12个文件。发布前核对源文件与已验收实验快照完全一致，并核对远端旧清单未被其他更新覆盖；通过既有 `sync_builtin_skills` 发布后，逐项回读真实S3对象，内容、大小、SHA-256均一致，其他默认技能哈希未变化。

发布及重启检查时AI任务队列为空。原AI Worker正常停止后，使用原启动参数与环境启动新Worker，加载确认来源承接及完整JSON文件交接代码，日志确认恢复5秒轮询。未改写历史任务、未代替用户发起业务审核；新第一阶段执行使用更新后的技能与Worker。验收明细保存在本次本地实验记录中。

## 2026-10-29 UI YAML 辅助复核

从当前默认库回读 `generate-ui-test-case` 的 35 个文件，以其为基线修改 `SKILL.md`、`references/semantic-review.md` 和 `references/handoff.md`。复核模式优先于生成和导出流程，只提交当前候选的证据和建议，不创建生成审计账本、不触发 YAML 重写；用户明确修订时才修改候选。保留已有动态取值、控件源码证据、业务目标和导入完整性规则。

同一变更已同步本地来源 `/home/xiaoming/下载/skills/default-skill-10-28/generate-ui-test-case`，通过默认技能发布服务更新；35 个文件逐项从真实 S3 回读，字节、大小和 SHA-256 一致，其他技能清单与摘要不变。skill 结构验证及 70 项脚本回归通过。两个 Worker 的辅助复核编排同步调整，本地空队列时重启 Pi Worker，已恢复轮询。生成/复核行为使用模型替身验证，本轮没有发起新的真实模型业务生成；证据在 `.scratch/ui-advisory-review/`。

## 2026-11-09 代码风险分析技能发布

从 `/home/xiaoming/下载/skills/default-skill-11-8/code-risk-analysis` 同步 `code-risk-analysis` 到系统默认技能库，共 6 个文件、6407 字节。发布后读取远端 manifest 和对象内容，6 个文件的内容、大小及 SHA-256 均与本地源一致。

## 可追溯测试点技能

功能测试的测试点阶段使用 `generate-traceable-test-points`，输入冻结的材料整理和测试范围风险分析，保存带来源、覆盖缺口和独立审查状态的 `traceable_test_points` 1.0 JSON；详细用例阶段按功能项与场景分批。旧 `categories` 阶段产物不再支持。输入、审查及下游交接见 [AI Worker 契约](../ai-worker/traceable-test-points.md)。

本地切换记录（2026-11-12）：已通过默认技能发布服务同步 `generate-traceable-test-points`（12 个文件）及受影响的 `generate-solution-test-cases`（6 个文件），从对象存储逐文件回读并核对内容。按用户确认清理包含旧格式测试点的 1 条功能生成链及其历史，并移除旧默认测试点 Skill；清理前后正式功能测试用例均为 827 条。AI Worker 已重启并恢复轮询。专项自动化测试通过；未创建真实模型业务运行，浏览器登录后的视觉效果尚未验收。

## 2026-11-13 清理旧技能并统一 mtx 名称

功能链路的四个阶段统一使用 `mtx-organize-requirement-material`、`mtx-analyze-functional-requirements`、`mtx-generate-traceable-test-points`、`mtx-generate-solution-test-cases`。已删除四个对应的非 `mtx-` 默认技能源目录，并清理 Worker 中按旧名称选择阶段和输出约束的兼容分支；测试与文档同步改为新名称。`extract-docx-enhanced-text`、`extract-richtext-enhanced-text` 等其他默认技能不在本次清理范围。

后续（2026-11-13）：确认 `extract-docx-enhanced-text`、`extract-richtext-enhanced-text` 已不在 Worker 选择路径上（材料阶段统一使用 `mtx-organize-requirement-material`），两个默认技能源目录已删除，测试与设计文档已改为新名称。部署后执行 `uv run --locked python -m testing_agent.cli.skills /app/default-skills --prune` 从系统默认技能库移除历史记录；项目自定义技能不受影响。

`testing_agent.cli.skills` 新增 `--prune`：普通同步只发布/更新源目录中的技能，`--prune` 在同步完成后删除源目录中已不存在的系统默认技能，项目自定义技能不受影响。本地已执行一次带 `--prune` 的同步，四个旧技能从默认库移除，文件按既有删除协议进入 S3 清理流程；四项 `mtx-` 技能的清单文件数与源目录一致。`tests/test_project_skill_space.py` 21 项、AI Worker 单元测试 468 项、`AiSkillLibraryPage.test.tsx` 2 项通过。未创建真实模型业务运行。

需求画布的用例图谱技能源已改名为 `mtx-analyze-test-case-relations`。Worker 按新名称下载，部署时需先将该技能同步至默认库，再切换 Worker。

本地已完成该技能切换（2026-11-13）：同步 `mtx-analyze-test-case-relations` 共 19 个文件，逐文件回读 S3 内容、大小及 SHA-256 一致；随后以 `--prune` 删除旧 `analyze-test-case-relations`（7 个文件），旧文件进入 S3 删除生命周期。Worker 代码中已无旧名称分支；运行中的 Worker 进程启动于改名之前，需在任务结束后重启才会按新名称取用技能。图谱专项 18 项单元测试通过，未执行真实模型生成。

## 2026-11-13 测试点增量复核规则同步

`mtx-generate-traceable-test-points` 的入口、独立审查协议、委派规则、设计审查和输出前自查共 5 处说明已对齐 Worker 的增量复核：初稿完整审查一次，修订后只核验变更、直接相关内容及未解决意见；保留删除前信息以检查覆盖丢失；整份候选继续做结构和引用校验；无实际修改时停止循环并保留意见。已移除修订后反复全量重审、不断累积历次意见的旧要求，输出 Schema 和校验脚本未改。

已同步 `/home/xiaoming/下载/skills/default-skill-new-11-13/mtx-generate-traceable-test-points`，并通过默认技能发布服务仅更新这一项。包内 18 个文件从真实 S3 回读，与仓库和下载目录的字节及 SHA-256 一致；其他默认技能摘要未变化。技能结构和引用路径检查、17 项增量复核及测试点回归通过；未发起新的真实模型业务生成。新任务按需获取更新后的技能，已下载技能的在途任务保持原快照。本次发布未推送 Git 远程分支。

## 2026-11-13 测试点程序分组生成

测试点初稿新增程序分派协议，直接使用已审核测试对象划分最多 3 个对象组和 1 个跨组公共组，最多同时执行 2 个；对象不足 2 个时保留单 Agent。各组读取完整冻结材料、按真实对象引用归属生成，越界结果只修复本组；汇总后统一编号并保留全局独立审查，后续继续增量复核，已有候选的人工“继续优化”保留原 ID 和单 Agent 修订路径。

`mtx-generate-traceable-test-points` 新增 `references/parallel-generation.md` 并更新相应入口和设计、自查、委派及审查说明，共 19 个文件。已通过默认技能发布服务仅更新这一项，逐文件从真实 S3 回读内容与 SHA-256，并同步 `/home/xiaoming/下载/skills/default-skill-new-11-13/mtx-generate-traceable-test-points`；其他默认技能摘要未变。Worker 全量 494 项（489 通过、5 项外部集成跳过）、控制面 142 项相关回归、前端状态和画布接入测试、类型检查及构建通过。深浅色和窄面板以开发预览验证，未额外发起真实模型业务生成；实际提速和生成质量仍需下一次真实任务验收。Git 远程分支未推送。

发布后确认 AI 队列无在途或排队任务，已重启本地 AI Worker 并验证恢复轮询；本地控制面已热加载新增进度状态。新任务使用分组生成代码及上述远端技能。

## 2026-11-13 UI 三阶段技能优化发布与名称切换

经用户确认，将已部署默认库的 `extract-ui-test-surface`、`map-functional-cases-to-ui-scenarios`、`generate-ui-test-case` 切换为对应的 `mtx-` 名称，发布下载目录 `default-skill-new-11-13` 中的更新版。三个技能分别为 13、21、50 个文件，共 84 个文件；同步更新仓库默认技能源，未推送 Git 远程分支。

发布修复了元素整理的信息覆盖、无 UI 范围与证据状态校验，场景设计的顺序、目标 ID 和定位字段约束；统一只读复核与单一 audit，默认导出可读 YAML，并以显式失败分支处理不可实现的设计目标。新增版本化执行能力说明及完整链路示例，现有 UI 产物版本与 YAML 业务字段保持不变。

发布前确认五个需求/功能测试技能与远端完全一致，本次未重复写入；已回读备份三个旧 UI 技能的 48 个文件。先发布新名称并校验，再于 AI 队列为空时按原启动命令和原环境重启本地 Worker；已验证新进程连续正常轮询，随后仅通过现有资源删除及文件延迟清理服务移除三个旧名称。其他默认技能与项目自定义技能清单未变化。

最终从真实对象存储回读八个目标技能的全部 156 个文件，内容、大小与 SHA-256 均与冻结源一致。UI 技能 101 项回归在本轮优化时通过；发布前 Worker 技能下载和 UI 三阶段专项 33 项通过，使用原 Worker 环境的启动依赖检查通过。未新增真实模型业务生成或浏览器业务执行。发布快照、旧版备份、清单差异、重启及回读记录位于 `.scratch/skill-refresh-20261113-0fuyh7if/`。

## 2026-11-15 API 技能整改与 mtx 名称切换

两个 API 默认技能源目录已按 mtx 技能结构整理并切换名称：`openapi-test-config-extractor` → `mtx-extract-interface-test-config`，`api-cases-yaml-generator` → `mtx-generate-api-test-case`。两个技能均改为中文 `SKILL.md`（输入／执行／输出与校验）并新增 `prompts/`（生成与输出前自查），规则和格式拆分到 `references/input-format.md`、`references/field-rules.md`、`references/output-format.md`；同时移除原 `SKILL.md` 中指向作者本机 Windows 目录的绝对路径引用。业务规则与平台校验边界保持不变；输出示例中的认证占位符统一为双花括号模板。

AI Worker 的阶段选择、技能常量、提示词、CLI 默认值和单元测试已同步切换为新名称，不保留旧名兼容分支。部署时先同步新技能，再切换 Worker；本地或集群发布后执行 `uv run --locked python -m testing_agent.cli.skills /app/default-skills --prune`，将旧名称从系统默认技能库移除（项目自定义技能不受影响）。本次仅完成仓库源与代码整理，未执行真实 S3／数据库发布、Worker 重启或模型生成验收。

## 2026-11-15 API 用例设计技能

新增系统默认技能 `api-case-designer`，源目录为 `apps/control-plane/default-skills/api-case-designer/`，包含 `SKILL.md`、`agents/openai.yaml`、`prompts/design-cases.md`、`prompts/design-self-review.md` 以及输入、输出和覆盖规则参考。技能只消费已审核的接口配置提取子集和需求上下文，输出 `api_test_design/1.0` JSON；平台在 Worker 内完成完整设计契约校验和生成对齐校验。

部署时沿用既有默认技能同步命令发布（本地 `uv run --locked python -m testing_agent.cli.skills default-skills`，集群由 Helm `skillsSync` Job 执行）。本次仅提交仓库源，未执行真实 S3 发布、Worker 重启或模型生成验收。

同时更新 `mtx-generate-api-test-case`：输入包含 `apiDesign` 时进入设计驱动模式，严格按设计逐条生成 YAML、落实 `statusClass` 状态区间断言和 `patch` 效果，不增加设计之外的用例、断言或提取规则；输入只有提取配置时保留原正向用例生成行为。

## 2026-11-16 API 三阶段技能发布到本地运行环境

从仓库 `apps/control-plane/default-skills/` 发布到本地运行中的控制面（MySQL + S3）：新增 `api-case-designer`（7 个文件，11698 字节），发布 `mtx-extract-interface-test-config`（7 个文件，10378 字节）和设计驱动版 `mtx-generate-api-test-case`（7 个文件，16083 字节）。仓库源中 `mtx-analyze-case-visualization` 的内容也与运行库不同，随本次同步更新（4 个文件，67140 字节）。

发布后对全部 16 个默认技能、213 个文件执行真实 S3 回读：文件集合、内容、大小及 SHA-256 与仓库源逐项一致，清单摘要校验通过，共 946194 字节。随后执行 `python -m testing_agent.cli.skills default-skills --prune`，删除旧名称 `api-cases-yaml-generator`（3 个文件）和 `openapi-test-config-extractor`（4 个文件），项目自定义技能未受影响；旧文件按既有删除生命周期回收。

发布与重启前确认 AI 队列无排队或执行中任务。本地控制面处于 `env=local` 自动重载模式并已加载三阶段代码；已重启 `mtx-ai-worker-codex.service`（PID 2274431），日志确认恢复 5 秒轮询。未发起真实模型三阶段生成，也未进行登录后的浏览器视觉验收，技能发布不代表三阶段实际生成质量已验收。
