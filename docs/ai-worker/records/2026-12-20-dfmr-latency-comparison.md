# 对接 DFMR 完整用例生成耗时对照

2026-12-20 · 北京时间 · 只读数据库与会话分析、离线调度回放

## 结论

12 月 3 日成功运行用了 4 分 44 秒。12 月 20 日最新运行在首轮独立审查结束时已用 71 分 47 秒，因需要澄清而失败。两次实测相差 67 分 03 秒。最新运行尚未进入修订、去重裁决、材料反查或终审，不能当作完整交付耗时。

按数据库中各自开始到结束的时间计算，最新一次约为早期的 15.2 倍。建议优先让局部审查与正文生成重叠，保留跨模块冲突与最终证据检查。第二优先级是减少重复材料和重复读取技能。完成性能对照前保持推理配置不变。

## 数据来源与可比性

| 运行 | 12 月 3 日 8a0ceee7 | 12 月 16 日 275b4bd8 | 12 月 20 日 022ae2c5 |
|---|---:|---:|---:|
| 开始至结束 | 09:49:41–09:54:25 | 10:29:58–11:33:24 | 17:20:08–18:31:55 |
| 平台时长 | 04:44 | 63:26 | 71:47 |
| 状态 | 成功 | 成功 | 澄清阻塞 |
| 模型 | deepseek-flash | deepseek-flash | glm-5.3-flash |
| Pi 会话推理档位 | 缺原始会话 | off | high |
| 测试点 | 58 | 132 | 74 |
| 冻结验收条件 | 无独立清单 | 132 | 217，实际参与 209 |
| 当前需求旧用例 | 未传入 | 冻结 63 条 | 冻结 163 条，本次未使用 |
| 正文并发上限 | 2 | 2 | 2 |
| 正文批次数 | 7 | 13 | 12，涉及 11 个模块 |
| 模块累计耗时 ÷ 批数 | 73.8 秒 | 47.5 秒 | 310.2 秒 |
| 正文或最终候选 | 最终 63 条 | 首轮 105 条，最终 95 条 | 初稿 57 条，未出候选 |

数据库按需求、阶段 detailed_cases 关联 ai_generation_attempts、ai_generation_stages、ai_generate_tasks，取 started_at、finished_at、冻结输入和 moduleGeneration。模型通过冻结连接编号关联 service_authorizations、shared_services，12 月 16 日和 20 日还用实际会话交叉验证。12 月 3 日没有找到对应 Pi 会话，无法恢复当时的真实推理档位、token 或重试。旧代码取运行前最近的 HEAD 祖先 `e53ae9ad`，不能排除当时未提交的改动。当前代码包括 `54b46ba6` 及工作区改动。12 月 16 日数据取自真实轨迹，不用 Git 提交日期反推当日未提交代码。

## 这次多出来的时间

| 12 月 20 日阶段 | 观测时间 | 解释 |
|---|---:|---|
| 反馈与规划 | 06:06 | 反馈命中 2 批，规划 48、26 个点并行。无历史匹配会话 |
| 正文 | 31:37 | 12 个会话，12 个批次均无需格式重发。单此阶段比旧版整个任务多 26:53 |
| 首轮独立审查 | 34:02 | 12 个模块批次加 1 个全局会话，首轮就发现 3 项澄清 |
| 平台和会话边界差额 | 00:02 | 以 Worker 整秒阶段边界和平台开始、结束时间计算 |

12 月 3 日的 7 个模块累计 516.6 秒，并发为 2，正文墙钟至少约 258 秒。旧版几乎整个任务都用于正文。12 月 20 日模块累计 3721.8 秒，增加至 7.2 倍，由批次增至 1.71 倍和单批均值增至 4.20 倍共同造成。并发不变。按 Pi 会话区间，正文和首审槽位利用率分别约 98% 与 99%。调整队列顺序无法收回几十分钟。

旧版 [detailed_batches.py](../../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/detailed_batches.py) 在 `e53ae9ad` 的 230–231、369–404 行仅在存在历史规划输入时调用规划，普通输入按模块生成，随后本地检查冲突、合并、分配编号并返回。旧技能也要求自查。当前的新增开销主要来自以下变化。

1. [全量规划](../../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/detailed_batches.py#L255)在非修订生成中仍执行。当前无历史核验时保留所有点，按目标分组和条件规模拆批，模型要核对触发、时机、条件编号和同号预期。当前冻结测试点 JSON 从 19975 字符增至 74639 字符，不能直接视为每批输入增长倍数。
2. [所有批次合并后才审查](../../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/detailed_batches.py#L511)。[独立审查](../../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/case_review.py#L357)等全部结果完成才汇总澄清。首个跨模块澄清约 18:09:34 已返回，另两项随后才出现。只在第一处冲突停止会丢掉其他问题。
3. 最新 12 份正文首轮提示合计 698124 字符，其中材料和范围约 82.6%。13 份审查首轮提示合计 899531 字符，其中两者约 69.6%。[material_view](../../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/prompt_scope.py#L18)主要删掉不相关定位字段，25 份请求都带 92 个材料块。每次会话独立读取技能。统计的是字符占比，不是费用、时长或可直接删除的比例。
4. 12 月 16 日与 20 日正文每批初始提示均值 57080、58177 字符，相差约 2%。每批记录的推理输出均值却分别为 7761、18064 token。按记录的总输出除以累计会话秒数，正文分别约 240、68 token/秒，审查约 216、61 token/秒。含工具交互、重试、模型服务及排队，不能解释为纯解码速度。off 时仍有推理用量。模型、档位、规则和输入一起变化，不能单独归因给思考强度。
5. 最新审查两次传输中断均恢复，按错误轮次到下轮开始的区间累计约 327 秒，不能全部从墙钟扣除。最慢的全局审查耗时 701 秒，与局部审查并行，未发生中断。对比日的准备历史开销不应再加到本轮。

## 审查重叠和保留边界

| 环节 | 证据和判断 | 建议 |
|---|---|---|
| 技能自查、模块独立审查 | 都读步骤与预期。前者是生成者自查，后者独立验证。模块返回的 verifiedCriteria 合计覆盖 207/209，未认可 G47 和 G129 | 保留独立判断。程序承担结构、引用范围等确定性检查；避免要求模型反复输出同样的格式说明 |
| 模块与全局审查 | 全局只查跨模块。最新全局单独提出 5 组疑似重复及 1 项跨模块术语冲突。局部另外揭示切片目录、开关来源等问题 | 两层都保留。局部先审，全局等稳定合并。重复候选需独立裁决，不能按标题直接删除 |
| 修订后再全局审查 | 12 月 16 日两轮全局均带 105 条，101 条内容相同，仅 4 个目标变更。当前 [global_windows](../../../apps/ai-worker/src/testing_agent_ai_worker/tasks/functional_case_generate/prompt_scope.py#L92) 在变更跨多个模块时仍可能带全部目标 | 只重算变更目标涉及的比较，旧目标仍作为必要对照；禁止漏掉新旧交叉冲突 |
| 模块映射、证据核实、最终目标检查 | 模块验证当时的条件与执行动作，后续检查合并后的步骤、依据与最终路径。合并会使旧编号失效 | 对未修改路径缓存已验证的客观映射与证据，按条件、步骤内容、依据及引用身份失效。不得把同一个判断当成两次独立投票 |
| 正向、反向和争议复核 | 12 月 16 日终审 132 个点有 2 个正反判断不一致，争议复核都判为缺口，其中 1 个只靠正向会漏掉 | 已有条件式反查（原 `target_audit.py`），保留触发、分支、时机、多条件和分歧保护 |
| 前置查漏和终审 | 12 月 16 日两次各查 132 点，84 点目标、阶段和实际用例路径相同，但纳入条件与证据后没有一个完整相同。当前 repair_gaps（原 `coverage_reconciliation.py`） 已限前置核对范围 | 不再把旧版两次全量扫描当成当前固定成本。保留终审，修复后限定受影响目标 |
| 材料反查和逐步依据 | 前者找材料中遗漏的行为，后者找用例中无依据的断言。两者方向不同 | 可共用材料索引，不能相互替代。现有 check_expectations（原 `expectation_basis.py`） 已把部分单路径判据与步骤依据合并核查 |

12 月 20 日 27 个会话的第一份提示词均不完全相同。12 月 16 日也没有发现完全相同的首条提示。只按原始请求去重，难以加速冷启动。真正重复的是上下文、技能读取和未改变路径的部分核对工作。

## 成功任务中容易漏算的后半段

12 月 16 日的 156 个 Pi 会话按时间及任务目录分组。该运行使用当时的历史库，不能把以下时长直接加到 12 月 20 日任务上。

| 环节 | 会话数 | 墙钟约值 |
|---|---:|---:|
| 准备及历史相关处理 | 38 | 07:21 |
| 正文 | 13 | 05:10 |
| 独立审查、局部修订、复审 | 21 | 08:51 |
| 材料反查、合并转移及举证 | 11 | 08:39 |
| 第一次逐点核对 | 9 | 01:23 |
| 缺口选路、补写和独立验收 | 6 | 12:31 |
| 证据、共用执行、逐步依据及重新对齐 | 36 | 10:42 |
| 其他材料与历史查漏 | 5 | 02:36 |
| 最终逐点核对与补写复核 | 17 | 06:12 |

后半段 84 个会话约 42 分 03 秒。若下一轮成功越过首审，优先测缺口补写及证据重算的成本。132 点两轮逐点核对中的正反检查虽有重合，合计只占约 3 分钟。

## 优化优先级与质量门槛

1. 保持两路正文和两路独立审查的各自上限，在模型服务和进程全局预算内尝试重叠。批次通过本地校验即可用稳定临时编号发起局部审查。跨批合并修复、标题改动或编号映射变化要废弃失效结果。全局比较、整批发布、租约取消、错误传播与预算约束保持。若限流上升就退回原调度。
2. 在规划前展示与本轮点和验收条件直接相关的未决规则，优先请人确认。未决问题不能自动改成肯定预期。可减少失败后重写 57 条用例的成本，不能承诺减少一次成功生成的时间。
3. 用固定版本技能及引用摘要预装必要规则，缓存不可变前缀。按依赖关系保留相关材料全文、父链、已确认答复、跨模块规则与冲突；无法证明无关时保留全文。不要跨会话携带生成者推理。
4. 为局部审查、步骤依据、补写复核和终审分别记录阶段耗时、依赖变化、模型重试和缓存命中。对同一冻结输入、同模型与同思考档位做多次对照，另报首次、重跑和成功交付耗时。只在未增加漏判、无依据预期、误合并或错误放行时上线。重点保留 G47、G129、深度类任务名称、下发开关、超时边界和五组重复候选的人工核对。

## 只读调度回放

按 12 月 20 日实际 12 批正文释放时间、13 批审查持续时间重排。规划与正文原顺序不动，局部按完成时间提交，同一时刻保留实际审查优先级，全局等待所有正文。原顺序回放 71:38，与实际平台时长相差 9 秒。理想重叠为 51:29；正文和审查均慢 20% 时为 60:33，慢 40% 时为 69:38。只是到首轮审查截止的情景估算，未建模合并后重审、服务限流和下游补写。若只能同时执行两个请求，按该样本工作总量下界约 70:48（含规划），几乎没有纯调度收益。

在原机器仓库根目录执行以下离线查询，仅读取本轮会话的本地文件。最后一行按早期样本检验时长差异，当前样本预期触发断言，非质量或上线阈值。原始会话不随文档提交。

```bash
python3 - <<'PY'
import datetime as dt, hashlib, json
from pathlib import Path
task = "20c879f4-3979-430e-b926-6004b1f371ad"
key = "task-" + hashlib.sha256(task.encode()).hexdigest()[:24]
rows = []
for p in Path("apps/ai-worker/runtime/sessions").glob("*.jsonl"):
    with p.open() as f:
        h = json.loads(next(f))
        if key not in h.get("cwd", ""):
            continue
        trace = [json.loads(line) for line in f]
    begin = dt.datetime.fromisoformat(h["timestamp"])
    end = dt.datetime.fromisoformat(trace[-1]["timestamp"])
    msg = next(x["message"] for x in trace if x.get("message", {}).get("role") == "user")
    prompt = "".join(c.get("text", "") for c in msg["content"])
    rows.append((begin, end, prompt))
rows.sort()
assert len(rows) == 27, "回放需要原任务完整的 27 份会话"
wall = (rows[-1][1] - rows[0][0]).total_seconds()
print("sessions", len(rows), "observed_seconds", round(wall))
from heapq import heappop, heappush
body = [r for r in rows if "【本批生成目标】" in r[2] and "mtx-generate" in r[2]]
reviews = [r for r in rows if '"reviewScope":' in r[2]]
assert len(body) == 12 and len(reviews) == 13
start = body[0][0]
planning = (start - rows[0][0]).total_seconds()
ready = {}
for s, e, prompt in body:
    targets = json.JSONDecoder().raw_decode(prompt.split("【本批生成目标】")[-1].strip())[0]
    for t in targets:
        ready[t["id"]] = (e - start).total_seconds()
jobs = []
for i, (s, e, prompt) in enumerate(reviews):
    d = json.JSONDecoder().raw_decode(prompt[prompt.index('{"material":'):])[0]
    release = max(ready[t["id"]] for t in d["targets"])
    if d["reviewScope"] == "global":
        release = max(ready.values())
    jobs.append((release, i, (e - s).total_seconds()))
for parallel, factor in [(False, 1), (True, 1), (True, 1.2), (True, 1.4)]:
    lanes = [0., 0.]
    for release, _, duration in (sorted(jobs) if parallel else jobs):
        t = max(heappop(lanes), release if parallel else max(ready.values()))
        heappush(lanes, t + duration)
    print("overlap", parallel, "factor", factor, "seconds", round(planning + factor * max(lanes)))
assert wall <= 284, "超过 12 月 3 日实测总时长"
PY
```
