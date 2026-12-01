# 运行时核验契约

首阶段主产物仍是 `ui_test_surface/1.0`。源码提取 Skill 先交付页面、容器、控件和交互；本 Skill 只在其上追加运行时核验结果。

## 源码控件

每个 `controls[]` 条目可增加：

```json
{
  "verification": {
    "status": "confirmed",
    "matches": 1,
    "tag": "button",
    "label": "保存",
    "reason": "",
    "locator": { "locatorType": "xpath", "locatorValue": "..." }
  }
}
```

- `status` 为 `confirmed`、`ambiguous`、`missing` 或 `not_checked`。
- `confirmed` 表示运行时唯一命中；`ambiguous` 表示命中多个；`missing` 表示源码候选均未命中；`not_checked` 表示未到达或源码没有定位候选。
- 运行时确认的定位同时追加到 `locatorCandidates`，使用 `evidenceType: "runtime"`、`confirmed: true`，并引用 `runtimeEvidenceRef`。

## 运行时补充

顶层新增：

```json
{
  "runtimeVerification": {
    "scopes": [
      {
        "scopeId": "page:page-video-job-detail",
        "pageId": "page-video-job-detail",
        "containerId": "",
        "route": "/data-acquisition/video-job/:id",
        "state": "视频作业",
        "reached": true,
        "reason": "",
        "durationMs": 1200,
        "sourceControls": 10,
        "confirmed": 8,
        "ambiguous": 1,
        "missing": 1,
        "notChecked": 0,
        "runtimeControls": 2
      }
    ],
    "controls": [
      {
        "runtimeControlId": "runtime-page:page-video-job-detail-1",
        "pageId": "page-video-job-detail",
        "containerId": "",
        "scopeId": "page:page-video-job-detail",
        "tag": "button",
        "role": "button",
        "label": "保存",
        "locator": { "locatorType": "xpath", "locatorValue": "..." },
        "matches": 1
      }
    ],
    "evidence": {
      "ev-1": { "matches": 1, "tag": "button", "label": "保存" }
    },
    "summary": {
      "sourceControls": 10,
      "confirmed": 8,
      "ambiguous": 1,
      "missing": 1,
      "notChecked": 0,
      "runtimeControls": 2
    }
  }
}
```

- `controls` 只放源码没有覆盖、运行时新增且可定位的控件。
- 没有名称且没有定位的图标按钮不进入补充清单。
- 源码有、运行时缺失的控件保留在 `controls`，通过 `verification.status` 标记，不删除。
