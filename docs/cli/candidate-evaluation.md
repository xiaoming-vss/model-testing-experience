# 功能候选离线核对

使用[离线检查脚本](../../scripts/evaluate_agent_candidates.py)在本机核对功能测试点。工具不调用模型，不使用平台写入接口。运行环境为控制面现有 Python 虚拟环境。输入仅限获准材料，使用本人可读的工作目录，勿把业务文件纳入版本控制。

先通过 candidate get 获取测试点和 basisSources 指向的材料与范围分析，逐一核对需求编号、候选及快照。比较平台和外部生成结果时只对照同一份冻结输入。CLI 返回的成功候选信封或原始产物 JSON 均可输入。工具不会联网补齐材料，也无法替调用者核实外部文件所属的快照。

```sh
apps/control-plane/.venv/bin/python scripts/evaluate_agent_candidates.py \
  --material material.json --scope scope.json --points points.json
```

- 同一修订链可加 `--parent original.json`，按标识列出新增、删除与修改项。独立生成的两版编号可能碰巧一致，应分别运行并按业务断言对照，不按编号判定同一目标。
- 新增完整用例可加 `--cases cases.json`。检查用例编号、非空步骤与同号预期、测试点引用、冻结断言及步骤证据。带历史核验结论的候选须走控制面历史校验流程，不使用该简化检查。
- inputsSha256 仅用于核对本次输入的材料及范围 JSON。points 按规范化标题统计重复项，assertions 按规范化测试点编号和断言内容统计重复项，不代表语义等价。不能比较两个版本的数量后直接判定质量优劣。
- testObjects、impactAreas、risks 统计实际引用项。缺失编号须人工区分排除、未确认与真实遗漏。引用存在也可能关联错误。pointsWithAssertions 表示该点至少包含一条未排除的断言，不能据此推断整个需求覆盖率。
- 在业务复核中单独检查组合、边界、独立门禁、证据与正文一致性、历史复用、未确认条件和无依据的拓展。脚本成功不代表可自动采用。结果中的差异编号、摘要与统计仍按项目资料保护。
