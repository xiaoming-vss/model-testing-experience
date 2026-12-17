# P2.1 生成图谱与阶段候选只读验收

- 日期：2026-12-15
- 状态：0.3.0 源码和隔离联调通过，未发布到日常站点
- 负责人：平台工程维护者
- 来源：[CLI 命令](../cli/README.md)、[Agent 契约](../cli/contract-v1.md)、[生成图谱访问决策](../control-plane/adr/0077-agent-generation-reads.md)
- 关联规范：[需求生成链](../control-plane/generation-chain.md)、[执行边界](../control-plane/adr/0076-agent-generation-workflow.md)、[验证命令](../commands.md#cli)

## 交付范围

新增 generation graph、generation status、candidate list、candidate get 四项 GET。Studio 允许按项目分别授权图谱摘要和候选正文。控制面负责校验需求归属、当前用户权限和令牌授权。CLI 的设备登录须显式追加 --generation 才申请新增权限，已有凭据保持不变。没有新增生成、审核、采用、导入入口或数据表。

## 验收结果

1. 编译后的 Linux CLI 使用回环地址连接隔离的控制面与 SQLite。测试助手创建材料、范围分析和测试点试生成候选。CLI 读取五条链和 17 个阶段，核对测试点为草稿、候选摘要不含正文、详情具有正文和冻结来源。通过原平台入口采用后，CLI 读取的当前候选编号和详情标记同步更新。Agent 本身未发起采用。
2. 用一次性 MySQL 8.4、Studio 生产构建预览、Chromium 和隔离密钥环验证设备登录与 PAT。两条路径均可选择六项权限，原七项查询正常。新需求可读图谱、状态和空候选列表，缺失候选被拒绝。撤销后查询失败。
3. 控制面定向测试 60 项通过，覆盖旧授权、正文隔离、跨阶段与跨项目拒绝、分页越界、采用指针和只读查询前后任务库存不变。Ruff 通过，生产源码 mypy 754 文件通过。额外对测试模块执行 mypy 时发现 24 处原有类型错误，位于三个测试辅助文件和本次新增测试之前的生成工作流测试代码，未在本轮修改。
4. Go test、vet 通过。Windows amd64 与 macOS arm64 仅交叉编译。根目录 unittest 共 103 项，99 项通过，4 项按环境跳过。Studio 的 Agent 相关测试、类型检查、局部 ESLint、Tailwind、边界、生产构建与包体积检查通过。

## 发布约束

本轮使用本地构建，未修改日常控制面进程、安装版本或既有 LDAP 授权。后续按控制面、Studio、私有 CLI 的顺序发布。要读取新数据，用户必须新签或重新授权相应项目操作。下一步的任务派发及外部结果提交仍需另行实现与验收。
