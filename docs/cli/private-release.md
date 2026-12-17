# Linux x86-64 私有分发与升级

本流程适用于受控内网的 Studio。静态下载路径为 /agent-dist/，不附带业务凭据，能访问该站点的人都可下载。请在网络或反向代理层限制站点范围。安装包不包含平台地址、用户配置、令牌或私钥。业务访问另行[授权](README.md#用户接入)。

## 用户安装

顶栏「Agent 接入」→「安装指南」。首次安装前通过独立可信渠道取得管理员发放的 SHA-256，和下载结果比对。网页显示值便于核对，不能单独用于建立信任。不要直接运行管道下载的脚本。请在本人专用空目录操作，使用正常用户权限。

**内网安装**。从安装指南下载安装器 mtx-install，并使用管理员提供的安装器摘要和版本。以下命令中的 MTX_SITE 为该站点的完整来源地址，去掉末尾斜线。仅本机回环允许 HTTP。

```sh
printf '%s  mtx-install\n' "$INSTALLER_SHA256" | sha256sum --check - &&
chmod u+x mtx-install &&
./mtx-install --url "$MTX_SITE/agent-dist/$VERSION/mtx-linux-amd64.zip"
```

**离线安装**。下载完整离线包 mtx-offline-linux-amd64.zip 并转移至目标机。先核对离线包摘要，再解压。安装过程无需 Go、Python、OpenSSL 或联网。

```sh
printf '%s  mtx-offline-linux-amd64.zip\n' "$OFFLINE_SHA256" | sha256sum --check - &&
unzip mtx-offline-linux-amd64.zip &&
chmod u+x mtx-install &&
./mtx-install --bundle mtx-linux-amd64.zip
```

运行 `~/.local/bin/mtx version` 和 `~/.local/bin/mtx schema`。若 PATH 未包含该目录，使用绝对路径或把它加入用户 PATH。业务查询需要能访问私有站点。安装器可通过 --dir 指定安装目录，不覆盖已有非托管命令。

## 升级与回退

安装器内置发布者的 Ed25519 验签公钥。检查清单签名、版本、系统架构、协议代次、文件长度和二进制 SHA-256，再于同一文件系统暂存并执行 version 自检。验证失败保持原入口。安装目录下的 .mtx-releases 保留已安装的签名包，入口使用相对软链接原子切换。安装期间通过文件锁排斥并行更改。

用已核验的安装器安装更高版本。相同版本只接受相同内容，低版本需显式选择。回退前确认旧版仍适用于当前 API。执行 `./mtx-install --rollback "$PREVIOUS_VERSION"`，若先前指定过 --dir 则重复指定。回退时重新校验旧包，不能恢复未曾安装的版本。密钥轮换后用与目标包匹配、经独立验证的安装器。首次安装没有上一版本。

## 管理员发布

1. 使用 Linux x86-64 发布机，准备 Go 1.27、OpenSSL 3、Python 3.11+ 以及命令矩阵要求的控制面和 Studio 测试依赖。将 Ed25519 签名私钥存放在仓库外的独立受控位置，文件权限 0600。私钥只需提供给发布进程，服务端和用户均不需要它。妥善备份，禁止通过聊天传输。
2. 先按[命令矩阵](../commands.md#cli)运行测试、构建和私有发布命令。每次变更使用新的三段数字版本。脚本会验证契约，在临时目录构建 CLI 和包含公钥的安装器，生成清单和签名并试装。版本目录不可覆盖，最后切换 current.json。重复发布相同输入应得到相同摘要。
3. 在 [Studio](../studio/README.md) 开发模式下通过 public 直接读取。生产发布需在构建 Studio 之前生成制品，或将完整目录安全传入前端构建上下文。版本目录和指针位于 apps/studio/public/agent-dist，受 Git 忽略，不能依赖新检出自动携带。检查生产静态文件与签发目录一致。Nginx 对缺失文件返回 404。
4. 独立分发安装器和完整离线包的 SHA-256，附公钥指纹与版本。保留旧版制品和签名验证材料。发现泄露时暂停发布，另行校验新安装器，不从受影响的下载源自动更新信任根。

[ADR 0074](../control-plane/adr/0074-private-cli-release.md) · [安装器源码](../../apps/cli/internal/installer/install_linux.go) · [发布工具](../../scripts/release_cli.py)

## 升级与流程校验

[0.8.0](../records/2026-12-16-agent-creation.md) 沿用 v1 契约，Linux x86-64 签名包包含迭代和需求创建命令。升级控制面时，核对[七张 Agent 表](../control-plane/database-schema.md#agent-授权与审计)，包括创建回执表 `agent_creation_receipts`。可先按上面的离线安装流程用独立目录试装。管理端正式切换前需要核对安装包和签名公钥摘要。升级前记录旧 CLI 版本，并将本人修改过的 Skill 备份至技能目录外。

```sh
mtx version
mtx skill verify --agent codex --name mtx-workflow
```

验证成功会返回当前 CLI 版本和内嵌 Skill 的 SHA-256。退出码 5 表示本地文件缺失或内容不同。该操作只读。先检查已有编辑，再把旧版移到技能目录外，在空位置执行 `mtx skill install --agent codex --name mtx-workflow` 并重新验证。Claude Code 将 codex 换为 claude-code，ZCode 换为 zcode。CLI 回退不会改写用户技能目录，需要同时核对已备份的 Skill 版本。

领取生成或修订包时，0.7.1 起会核对需求、阶段、尝试编号、规则摘要和材料结构。修订还需匹配候选、快照和 ready 状态。摘要覆盖 Skill 名称、适配说明和平台发出的规范化 JSON 结构，用于检出内容不一致。它不验证业务内容真伪，签名安装包与可信站点仍须独立核验。出现不一致时退出 8，禁止沿用不匹配的数据提交。


### 跨版本注意事项

- 0.8.0 新增迭代和需求的预览、创建共四项命令。新权限默认关闭，需要时在设备登录或签发 PAT 时逐项申请。
- 0.7.0 与 [0.7.5](../records/2026-12-16-agent-cli-p35.md) 的 23 项业务命令使用相同的 v1 目录。0.2.1 仅有早期查询能力。安装页按当前发行版显示支持的参数。升级程序不增加权限，缺少的权限需另行授权。
- 升级前先处理在途写入。0.7.5 的提交保护需要同一授权和本机目录中的准备记录。0.7.0 的准备包没有该记录。旧提交结果不明时先用原客户端核对，不要直接重新派发。详见[断点恢复](checkpoints.md)。
- 如需回滚，在空闲时用已独立校验的安装器执行 `./mtx-install --rollback 0.7.0`，通过 `mtx version` 确认切换。把新版 Skill 移出加载目录，再恢复升级前备份。0.7.0 不支持 skill verify，可在独立目录安装对应版本的原件并与备份比对。曾修改过的技能请单独保留差异。再次升级时使用原签名包，恢复新版技能并重新核对摘要。
- 某台客户端的回滚不会改变 Studio 的默认下载版本。站点回退时应恢复已校验的上一份 current.json 及其配套制品，核对同源下载与本地摘要。不可让旧索引指向缺失目录。发布目录不纳入 Git，部署到其他内网站点时要随 Studio 构建产物一并交付。
