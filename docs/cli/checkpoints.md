# MTX CLI 提交校验与断点恢复

生成提交从 [0.7.5](../records/2026-12-16-agent-cli-p35.md) 起使用本地断点。迭代与需求创建使用[服务端预览凭证和请求编号](README.md#创建迭代与需求)。使用 `mtx version` 检查实际二进制。测试前为当前身份选择专属用户目录。相同站点、授权、profile、命令组、需求、类型、阶段及修订父候选和快照共用一个断点。不同机器或不同本地配置目录不会同步。

## 生成前后

`external prepare` 和 `review prepare` 成功后，CLI 在本机保存预检所需的输出结构、冻结引用及断言的摘要。请单独妥善保存原生成文件，CLI 不会为你保存或还原正文。0.9.0 会拒绝缺少 v2 版本标记的旧准备包。已确认无未决写入时重新 prepare。升级前先处理在途写入。若提交结果不明确，先按原版本核对平台结果，切勿直接换号重交。

以下示例使用设备身份。PAT 模式把 profile 选项改为 --pat-stdin，由秘密管理器为每次调用提供输入。站点和授权参数用于选择本地断点，单独的 validate 和 resume 不发 HTTP，不代表当前授权在服务端仍然有效。

```sh
mtx external validate --site "$MTX_SITE" --profile "$MTX_PROFILE" --requirement "$R" --stage detailed_cases --attempt "$A" --file cases.json
mtx external resume --site "$MTX_SITE" --profile "$MTX_PROFILE" --requirement "$R" --stage detailed_cases
mtx review validate --site "$MTX_SITE" --profile "$MTX_PROFILE" --requirement "$R" --stage "$STAGE" --candidate "$C" --snapshot "$S" --attempt "$A" --file revised.json
mtx review resume --site "$MTX_SITE" --profile "$MTX_PROFILE" --requirement "$R" --stage "$STAGE" --candidate "$C" --snapshot "$S"
mtx generation resume --site "$MTX_SITE" --profile "$MTX_PROFILE" --requirement "$R" --kind function --stage "$STAGE"
```

校验时使用本次 prepare 返回的完整 attemptId。校验通过并获得写入授权后，将 validate 换成 submit，其他参数和文件保持一致。submit 自动重复相同的本地校验，无需依赖模型主动调用 validate。退出 2 并显示 sent=false 表示未发出请求。按路径和提示修正本地产物。五个命令可分别通过 --help 或 `mtx schema external.validate` 等查询。原 schema 清单及 --all 仍只描述服务端契约。

- 本地检查包括常用结构、必填项、引用、枚举、类型、最小条数和文本长度。只实现 MTX 使用的部分 JSON Schema 规则。
- 范围分析核对来源和 nonTestableBlocks 互斥、合并后覆盖全部材料块。测试点核对六类来源、内嵌断言编号及材料归属。外部只允许 self_review_only，不得代填人工确认。
- 完整用例逐条核对 assertionEvidence 的断言和父点、原文、材料块、状态、步骤号、步骤标识及操作和预期。历史复用核对 pointRefs 与 coveredAssertionIds。排除和待确认均须有依据，混合点仍须覆盖可执行断言。权限、实际历史引用和最终业务判定由平台复核。
- 外部生成或修订的 64 位十六进制 attemptId 不可用于平台任务 progress、wait 或 cancel。

## 恢复判断

先确认站点和身份，查询原命令组的 resume，再读实时状态。返回同一范围最近一次准备或写入的记录。只有成功写入的回执才能定位新候选，prepared 不是派发成功。

| 状态 | 处理方式 |
|---|---|
| prepared | 尚无本次提交回执。使用原准备结果和文件继续，勿将不同编号的材料混用 |
| uncertain | 已在发送前保存意图，但没有确定结果。只能按原授权、原编号及相同内容重放。平台派发保留原 request-id、连接及其他参数。review.record 先用 review get 对照，已保存报告或答复匹配后自动更新断点 |
| submitted | 外部提交按 candidateId 回读，修订另查父子关系。平台派发按 attemptId 查进度。自检按原候选及快照读 review get。不要从 submitted 推断已采用或已导入 |
| rejected | 已知服务端校验未通过。看 message 与 data.hint，先修正内容。上游或身份已变化时重新规划 |
| blocked | 核对身份、权限或阶段占用。stage_active 时等原任务结束再恢复。不要自动取消 |

## 限制与存储

- 不自动循环写入。相同的已拒绝请求直接拦截。相同服务端校验错误连续两次或不同校验错误累计三次后冷却 600 秒。结果不明时同一写入最多尝试三次（含首次），达到上限且仍不明时同样冷却。以 retryAfterUnix 指示的 Unix 秒数为准。等待结束仍需核对原意图。首次提交时参数错误或本地校验失败未触及平台，不消耗网络重试次数。
- 本机锁覆盖准备和受保护写入。冲突时停止，稍后读断点。此限制不会跨机器、授权或配置目录生效，不替代服务端幂等与限流。
- 状态目录为 Go os.UserConfigDir 下的 mtx/checkpoints-v1。Linux 默认在 ~/.config 下，遵循 XDG_CONFIG_HOME。文件名按作用域摘要生成。文件保存操作、编号、状态、错误类别、计数、输出结构与摘要，不保存令牌、输入材料、问题回答或生成正文。每个范围最多保留最近 16 份预检结构，最近操作回执仅一份。断点文件不会随远端授权撤销自动删除，按内部保留要求清理前确认无在途写入。
