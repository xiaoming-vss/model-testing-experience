# 2026-12-24 UI 用例生成轻量化（录制式探索 + 独立回放）实施计划与跨项目契约

- 日期：2026-12-24
- 状态：现行（开发实施基准）
- 负责人：platform maintainers
- 来源：本地 MTX 现状核对与 UI 用例生成轻量化改造方案定稿
- 关联规范与 ADR：[元素库](../control-plane/ui-element-library.md)、[数据库基线政策](../control-plane/adr/0014-pre-release-single-baseline.md)、[验证命令矩阵](../commands.md)

---

## 1. 背景与已定稿决策

为解决现有 UI 三阶段生成（`ui_surface` → `ui_design` → `ui_yaml`）流程重、多次转译失真、探索与执行环境割裂、以及交付前未做真实回放的问题，本计划在保留原有三阶段链路的同时，新增 **Phase 1 试点链路（`ui_recorded/1.0`）**，并同步落地 **Phase 0 体验修正**。

已确认的 3 项产品与工程决策：
1. **仓库画像为可选增强**：若当前需求已有采用的仓库画像，配置弹窗默认带出推荐前端/全栈仓库并锁定 commit；无画像或未关联 GitLab 时允许以纯浏览器模式启动。彻底取消无实际消费的「材料整理」强前置。
2. **写操作采用三层安全护栏**：默认 `read_only`（拦截非 `GET/HEAD/OPTIONS` 及危险按钮）；用户可显式切换 `allow_write`（允许测试环境常规新建/编辑/提交），但仍默认拦截高危不可逆操作（批量删除、清空、注销、支付、发短信/邮件、改全局权限），且探索与独立回放自动使用独立唯一后缀隔离测试数据，提交超时/结果不明时强制先查证、禁止盲目重试。
3. **独立回放由 `ai-worker` 在单任务内委托真实 `api-ui-worker` 执行**：避免 `ai-worker` 维护第二套执行器导致的语义漂移（如 `surface_browser.py` 的 `exact: true` 与 `api-ui-worker/locator.py` 默认匹配差异），也避免引入跨 Worker 拆断状态机。

---

## 2. 跨项目精确契约（四子系统唯一实施依据）

> 所有并发开发的子系统必须严格遵守本节定义，字段名采用控制面既有 camelCase JSON 约定（Python Pydantic `alias_generator=to_camel`）。

### 2.1 控制面外部 REST API

挂载位置：`apps/control-plane/src/testing_agent/modules/requirements/routers/requirements.py`（前缀 `/v1`）。

#### A. 启动录制式 UI 生成
- **路由**：`POST /v1/requirements/{requirement_id}/generation/ui/recorded-runs`
- **请求体**（`UiRecordedRunRequest`）：
  ```json
  {
    "requestId": "uuid",
    "connectionId": "llm_connection_id",
    "environmentId": "ui_environment_id",
    "functionCaseIds": ["fc_001", "fc_002"],
    "writeMode": "read_only",
    "sourceProfileCandidateId": null,
    "sourceRepositoryId": null,
    "sourceCommitMode": "profile",
    "gitlabConnectionId": "",
    "ephemeralLoginNote": null,
    "instruction": ""
  }
  ```
  - `functionCaseIds`：必填，非空去重数组，必须全部属于当前需求且 `invalidated_at IS NULL`。
  - `environmentId`：必填，必须属于当前项目且 `ApiEnvironment.kind == "ui"`。
  - `writeMode`：`"read_only" | "allow_write"`，默认 `"read_only"`。
  - `sourceRepositoryId`：可选。提供时要求存在已采用的仓库画像并校验 `sourceProfileCandidateId`（若传），按既有 `UiGenerationSourceService.resolve_current` 锁定前端/全栈仓库与 commit；省略时走纯浏览器模式（不校验 GitLab 连接和仓库画像）。
  - `ephemeralLoginNote`：可选，加密存入 `AiGenerationAttempt.ui_browser_credentials`，运行结束后按现有机制清除。
- **响应体**：复用 `CandidateRunResult`（`{ requestId, attemptId, replayed }`）。
- **候选落点**：直接写入 `ui` 生成链的 **`ui_yaml` 阶段**（无需前置 `ui_surface`/`ui_design` 候选），`source.uiWorkflowVersion = "ui_recorded/1.0"`。

#### B. 单条/失败用例重试
- **路由**：`POST /v1/requirements/{requirement_id}/generation/ui/recorded-runs/{candidate_id}/retry-cases`
- **请求体**（`UiRecordedRetryRequest`）：
  ```json
  {
    "requestId": "uuid",
    "expectedCandidateToken": "token",
    "connectionId": "llm_connection_id",
    "functionCaseIds": ["fc_002"],
    "environmentId": null,
    "writeMode": null,
    "gitlabConnectionId": "",
    "ephemeralLoginNote": null,
    "instruction": ""
  }
  ```
  - 从 `candidate_id` 对应候选的 `uiRecordedCases` 中继承未重试且已通过用例的结果，仅重跑 `functionCaseIds` 子集并在完成后合并产出新候选。
- **响应体**：复用 `CandidateRunResult`。

#### C. 候选详情与当前内容扩展
- `CandidateDetailView` 与 `CurrentStageView` 增加可选字段：
  - `uiRecordedCases: dict[str, JsonValue] | None = None`（当 `ui_yaml` 候选举证/配置含 `uiRecordedCases` 时返回完整 `ui_recorded_cases/1.0` 对象）。

#### D. 正式导入兼容（`ui_generate_import.py`）
- `frozen_ui_items` 优先检查 `snapshot.config.get("uiRecordedCases")`：
  - 存在时：以 `uiRecordedCases["cases"]` 中 `status in {"verified", "partial"}` 且 `replay.status == "success"` 的用例作为可导入项来源，构建 `bindings`（`functionCaseId`、`functionCaseTitle`、`coverage`、`limitations`）、`module` 和可选 `softwareRepositoryId`（纯浏览器模式为 `None`），**不读取 `uiDesign`**。
  - 不存在时：保持原有 `uiDesign` 路径不变。

---

### 2.2 控制面内部 Worker 接口（`ai-worker` ↔ `control-plane` ↔ `api-ui-worker`）

挂载位置：`apps/control-plane/src/testing_agent/modules/workers/routers/ai_worker.py`（前缀 `/internal/ai-worker`，带 `verify_worker_token` 与 `DirectWorkerAuthority` 租约校验）。

#### A. 发起草稿独立回放
- **路由**：`POST /internal/ai-worker/tasks/{task_id}/ui-draft-replay`
- **请求体**：
  ```json
  {
    "attemptId": "attempt_id",
    "functionCaseId": "fc_001",
    "caseName": "新建项目并校验列表展示",
    "stepsJson": [ ... ],
    "timeoutMs": 180000
  }
  ```
- **控制面行为**：
  1. 校验 `task.task_type == "ui_case_generate"`、租约与 `attemptId` 归属、`source.uiWorkflowVersion == "ui_recorded/1.0"`。
  2. 执行 `validate_ui_import_step` + `require_complete_ui_steps` 静态校验，并用冻结的 `environmentId` 校验所有 `{{var}}` 可解析（复用 `missing_variables`）。
  3. 创建 `UiTestCaseRun`（`case_id=None`、`trigger_type="ai_draft_replay"`、`environment_id=frozen_env_id`、`snapshot_json` 包含 `runId`/`suite`/`case`/`environment`/`aiAttemptId`）和 `WorkerTask(domain="ui", task_type="case_debug")`，并调用 `notify_task_available()`。
- **响应体**：`{ "runId": "run_xxx", "workerTaskId": "wt_xxx", "status": "pending" }`。

#### B. 查询草稿回放结果
- **路由**：`GET /internal/ai-worker/tasks/{task_id}/ui-draft-replay/{run_id}`
- **校验**：确认 `run.trigger_type == "ai_draft_replay"` 且 `run.snapshot_json["aiAttemptId"] == authority.attempt_id`。
- **响应体**：
  ```json
  {
    "runId": "run_xxx",
    "status": "pending | running | success | failed | error | canceled",
    "durationMs": 6420,
    "errorMessage": "",
    "tracePath": "...",
    "stepResults": [ ... ],
    "usedVariables": [ ... ]
  }
  ```

#### C. 探索期环境变量按需解析（仅桥接层调用，禁止入 Prompt）
- **路由**：`POST /internal/ai-worker/tasks/{task_id}/ui-env-variables/resolve`
- **请求体**：`{ "names": ["baseUrl", "adminUser", "adminPassword"] }`
- **响应体**：`{ "values": { ... }, "missing": [], "secretNames": ["adminPassword"] }`
- 说明：若本次任务带加密 `ephemeralLoginNote`，仍通过既有 `GET /internal/ai-worker/tasks/{task_id}/ui-surface-browser`（扩展允许 `ui_yaml` + `ui_recorded/1.0`）读取并在结束后清除。

#### D. `ai_draft_replay` 变量写回隔离
- `ui_run_variables.py` 中 `write_run_variables` 检测到 `authority.run.trigger_type == "ai_draft_replay"` 时，**禁止向数据库 `ApiEnvironmentVar` 写入或新建行**，仅在 `authority.run` 上记录写入并返回虚拟结果；`api-ui-worker` 在本次 run 内存变量表内保留后置提取值供后续步骤使用。

---

### 2.3 数据库单一基线变更（`apps/control-plane`）

遵循单一基线政策，直接编辑 `apps/control-plane/alembic/versions/20261103_0001_v1_baseline.py` 和 `models/ui_test_case_run.py`：
- `ui_test_case_runs.case_id`：`nullable=True`（正式用例调试仍传 `case_id`，`ai_draft_replay` 草稿回放为 `NULL`）。
- `ui_test_case_runs.trigger_type` 注释更新为：`manual/live_debug/ai_draft_replay`。
- `live_debug_cleanup.py` 将 `trigger_type == "ai_draft_replay"` 纳入过期运行清理范围。

---

### 2.4 产物契约：`ui_recorded_cases/1.0`

`ai-worker` 完成 `ui_recorded/1.0` 任务后：
- `intermediate_json_text`：`{"uiRecordedCases": <如下 JSON 对象>}`
- `output_yaml`：由 `cases` 中 `status in {"verified", "partial"}` 且 `replay.status == "success"` 的条目编译出的标准平台 UI 用例 YAML 列表（均满足 `orderNo` 从 1 连续递增、无 `missingFields`）；若全部用例均被阻塞或疑似缺陷，输出 `[]`。
- `result_summary_json`：
  ```json
  {
    "uiWorkflowVersion": "ui_recorded/1.0",
    "stage": "ui_yaml",
    "caseCount": 2,
    "recordedSummary": {
      "total": 3,
      "verified": 1,
      "partial": 1,
      "blocked": 1,
      "suspectedDefect": 0
    }
  }
  ```

`uiRecordedCases` 完整结构：
```json
{
  "schemaVersion": "ui_recorded_cases/1.0",
  "environmentId": "env_xxx",
  "environmentName": "测试环境 A",
  "baseUrl": "https://test.example.com",
  "writeMode": "read_only",
  "sourceRepository": {
    "softwareRepositoryId": "repo_xxx",
    "pathWithNamespace": "org/web-admin",
    "branch": "main",
    "commit": "a1b2c3d4",
    "sourceConsulted": false
  },
  "cases": [
    {
      "functionCaseId": "fc_001",
      "functionCaseTitle": "新建项目并校验列表展示",
      "module": "项目管理",
      "name": "新建项目并校验列表展示",
      "status": "verified",
      "coverage": "full",
      "limitations": [],
      "blockingCategory": null,
      "blockingReason": null,
      "repairRounds": 0,
      "stepsJson": [],
      "stepMapping": [
        {
          "sourceStepNo": 1,
          "sourceAction": "...",
          "sourceExpected": "...",
          "mappedStepOrders": [1, 2],
          "expectationCoverage": [
            { "quote": "...", "status": "covered", "stepOrder": 2, "reason": "" }
          ]
        }
      ],
      "replay": {
        "runId": "run_xxx",
        "status": "success",
        "durationMs": 6420,
        "failedStepOrder": null,
        "errorMessage": "",
        "tracePath": "",
        "stepResults": []
      },
      "metrics": {
        "exploreDurationMs": 18200,
        "replayDurationMs": 6420,
        "llmCalls": 6,
        "sourceFilesRead": 0,
        "cacheHits": 2
      }
    }
  ]
}
```
- `status` 枚举：`"verified" | "partial" | "blocked" | "suspected_defect"`。
- `coverage` 枚举：`"full" | "partial" | "excluded"`。
- `blockingCategory` 枚举：`null | "auth" | "permission" | "captcha" | "test_data" | "environment" | "locator_ambiguous" | "write_mode_required" | "high_risk_action" | "replay_unavailable" | "repair_exhausted"`。
- `sourceRepository`：纯浏览器模式为 `null`。

---

## 3. 并发子话题拆分与文件归属（零冲突边界）

| 子话题 | 分支名（基于 `feat/ui-recorded-generation`） | 独占可编辑范围 | 核心交付 |
| --- | --- | --- | --- |
| **Worker 1 (`ui-rec-cp`)** | `ui-rec-cp` | `apps/control-plane/**`（不含 `default-skills/mtx-record-ui-test-case/**`） | 基线与模型改动、录制派发/重试 API、内部 `ui-draft-replay` 与变量解析 API、回放变量写隔离、`ui_generate_import.py` 兼容、单元与 API 测试 |
| **Worker 2 (`ui-rec-aiw`)** | `ui-rec-aiw` | `apps/ai-worker/**` + `apps/control-plane/default-skills/mtx-record-ui-test-case/**` | 平台 14 关键字探索桥接（对齐 `locator.py` 无 `exact: true` 漂移、双写模式与高危拦截）、单用例探索+独立回放+≤2 轮修复执行器、批次内定位缓存、新默认 Skill 与单元测试 |
| **Worker 3 (`ui-rec-uiw`)** | `ui-rec-uiw` | `apps/api-ui-worker/**` | 支持 `case_id` 为空的 `ai_draft_replay` 快照执行、确保 `saveTo` 内存变量流转与非持久化写回兼容、截图/Trace 与单元测试 |
| **Worker 4 (`ui-rec-studio`)** | `ui-rec-studio` | `apps/studio/**` | Phase 0（`UiGenerationInputsModal` 增加功能用例勾选 + 修正第 97 行失实提示）+ Phase 1（`UiRecordedGenerationModal`、`UiRecordedReviewView`、API 契约、单条重试、一键预览并导入）与 `npm run verify` |

---

## 4. 验收与合入门禁

各子话题完成并合入 `feat/ui-recorded-generation` 后，按 [验证命令矩阵](../commands.md) 执行：
1. `apps/control-plane`：`uv run --locked --extra dev python scripts/check.py --fast` + 定向新增测试 + 默认技能测试。
2. `apps/ai-worker`：`uv run --locked --group dev python -m unittest discover -s tests -v` + `ruff check .` + `ruff format --check`。
3. `apps/api-ui-worker`：`uv run --locked --extra dev python -m pytest -q` + `ruff check` + `mypy`。
4. `apps/studio`：`npm run verify`。
5. 根目录：`python3 scripts/check_docs.py` + `python3 scripts/sync_contract_copies.py --check`。
6. 若本地运行环境开启 AI Worker，按根 `AGENTS.md` 同步 `default-skills/mtx-record-ui-test-case/` 并核验 SHA-256（未启动本地存储时记录为待本地运行验收）。
