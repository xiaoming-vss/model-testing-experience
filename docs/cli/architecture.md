# MTX CLI 工程分层

[客户端源码](../../apps/cli/)使用一个 Go 模块构建两个独立可执行文件。命令行参数、标准输出、退出码、授权选项、断点和安装目录是兼容性检查的重点。业务契约见 [Agent v1](contract-v1.md)。

## 一条命令经过哪些包

| 包 | 职责 |
| --- | --- |
| [cmd/mtx](../../apps/cli/cmd/mtx/main.go) | 注入参数和标准流，返回进程退出码 |
| [app](../../apps/cli/internal/app/run.go) | 加载契约，处理离线发现、Skill 和诊断，选择命令并输出结果 |
| [commands](../../apps/cli/internal/commands/) | 解析选项，区分设备和 PAT，分发登录、退出和业务命令 |
| [auth](../../apps/cli/internal/auth/device.go) / [credentials](../../apps/cli/internal/credentials/store.go) | 前者负责设备授权、轮询和撤销，后者独占密钥环调用和标准输入凭据读取 |
| [services](../../apps/cli/internal/services/) | 绑定命令、父资源、请求体和响应结构，处理创建、生成、等待、回读和不确定结果 |
| [checkpoint](../../apps/cli/internal/checkpoint/) | 按授权和业务目标加锁，管理写前记录、预检摘要、重试上限和自检回读 |
| [platform](../../apps/cli/internal/platform/client.go) | 校验站点，执行有超时和响应大小限制的 HTTP 请求，禁止跟随重定向 |
| [validation](../../apps/cli/internal/validation/) | 参数和响应校验、回执归属、文件读取、规则摘要和候选预检 |
| [output](../../apps/cli/internal/output/) | 统一结果结构、错误信息过滤和 JSON 输出 |
| [catalog](../../apps/cli/internal/catalog/) / [skills](../../apps/cli/internal/skills/) | 提供离线命令契约、工作流拼装、安装和摘要校验 |
| [cmd/mtx-install](../../apps/cli/cmd/mtx-install/main_linux.go) / [installer](../../apps/cli/internal/installer/) | 入口保留发布器注入的 main.publicKey，安装器独立处理下载、签名核验、升级和回滚 |

## 功能生成契约

[同步清单](../../scripts/contract-copies.json)将控制面范围与测试点 Schema、完整用例默认技能的输出 Schema 同步到 [CLI 内嵌目录](../../apps/cli/internal/catalog/functional/)。变更后运行 `python3 scripts/sync_contract_copies.py`，用 `--check` 检查副本漂移。不要直接编辑副本。

[准备包冻结](../../apps/cli/internal/validation/freeze.go)核对共有字段及嵌套定义，允许平台按外部权限收窄输出，并要求完整用例提供断言证据。每轮仍用服务端准备包的规则摘要和 outputSchema，CLI 仅执行本地可确定的检查。[三阶段联调](../../tests/fixtures/agent_functional_v2.py)由 `python3 -m unittest tests.test_agent_cli_contract` 运行，签名发布前也会运行。测试使用临时 SQLite 和回环地址，检查错误产物在发送前被拒，合法产物可回读和幂等重放。

## 如何扩展

新增查询时先核对 [契约生成器](../../scripts/generate_agent_contract.py) 和控制面授权。普通查询复用契约驱动的路径、参数和响应校验。存在资源归属约束时补充 [回执核对](../../apps/cli/internal/validation/receipt.go) 和错误归属测试。

新增写操作时在 [Prepare](../../apps/cli/internal/services/request.go) 绑定路径和请求体。缺失 POST 实现时拒绝发送。读取凭据前先完成参数与文件检查。请求执行时由 [Guard](../../apps/cli/internal/checkpoint/guard.go) 决定是否进入写前记录和恢复流程。创建使用服务端预览凭证和请求编号，生成提交使用本地断点。按操作选择恢复方式，覆盖响应丢失、重复调用和身份不匹配。只有通过响应结构和回执归属校验的结果才能被当作成功回执。

调整包依赖时同步审查 [架构测试](../../apps/cli/internal/architecture/layers_test.go)。它解析两个入口和 internal 下所有生产 Go 文件，包含当前系统未编译的文件。新包需登记直接依赖。入口只保留启动逻辑，安装器与业务命令不能互相导入。回归命令见[检查矩阵](../commands.md#cli)。
